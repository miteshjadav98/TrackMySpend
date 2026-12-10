/** Drive the recorder and composer with synthetic audio and a stub transcription API. */
import { expect, test, type Page } from "@playwright/test";
import type { ConversationDetail } from "@moneymoney/contracts";
import { mockApp } from "./fixtures/reports";

const ID = "01940000-0000-7000-8000-000000000010";
const CREATED = "2026-11-24T06:00:00Z";
const TRANSCRIPT = "Spent ₹350 on dinner.";

test.beforeEach(async ({ page }) => {
  await mockApp(page);
});

async function chat(page: Page, enabled = true) {
  const detail: ConversationDetail = {
    conversation: { id: ID, title: "Voice test", status: "active", createdAt: CREATED, lastMessageAt: CREATED },
    messages: [], hasMoreMessages: false, pendingInteraction: null, suggestions: [],
  };
  await page.route("**/api/v1/voice/config", route => route.fulfill({ json: { enabled } }));
  await page.route(`**/api/v1/conversations/${ID}`, route => route.fulfill({ json: detail }));
  await page.route("**/api/v1/reports/summary**", route => route.fulfill({ json: {
    period: { start: "2026-11-01", end: "2026-11-24", label: "November" },
    baseCurrency: "INR", currencies: [], transactionCount: 0, generatedAt: CREATED,
    dataSource: "Browser fixtures",
  } }));
  const response = await page.goto(`/chat/${ID}`);
  expect(response?.headers()["permissions-policy"]).toContain("microphone=(self)");
}

async function fakeMicrophone(page: Page, mode: "allow" | "deny" | "unsupported" | "oversized" = "allow") {
  await page.addInitScript(mode => {
    const state = Object.assign(window, { microphoneRequests: 0, stoppedTracks: 0 });
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        state.microphoneRequests++;
        if (mode === "deny") throw new DOMException("Denied", "NotAllowedError");
        return { getTracks: () => [{ stop: () => state.stoppedTracks++ }] };
      },
    });
    if (mode === "unsupported") {
      Object.defineProperty(window, "MediaRecorder", { value: undefined });
      return;
    }
    class TestRecorder {
      static isTypeSupported(type: string) {
        return type === "audio/webm;codecs=opus";
      }
      state = "inactive";
      mimeType = "audio/webm;codecs=opus";
      ondataavailable: ((event: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() {
        this.state = "recording";
        if (mode === "oversized") {
          setTimeout(() => this.ondataavailable?.({ data: new Blob([new Uint8Array(8_000_001)]) }), 10);
        }
      }
      stop() {
        this.state = "inactive";
        queueMicrotask(() => {
          this.ondataavailable?.({ data: new Blob(["synthetic-audio"]) });
          this.onstop?.();
        });
      }
    }
    Object.defineProperty(window, "MediaRecorder", { value: TestRecorder });
  }, mode);
}

function stats(page: Page) {
  return page.evaluate(() => {
    const state = window as unknown as { microphoneRequests: number; stoppedTracks: number };
    return [state.microphoneRequests, state.stoppedTracks];
  });
}

function reply() {
  return { transcript: TRANSCRIPT, language: "en-IN", durationMs: 1400, requestId: "voice-test" };
}

test("the inline mic shows live frequency bars from its recording stream", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.addInitScript(() => {
    const AudioContext = window.AudioContext;
    const state = Object.assign(window, {
      microphoneRequests: 0,
      signal: { gain: null as GainNode | null, track: null as MediaStreamTrack | null },
      closedMeters: 0,
    });
    class MeterContext extends AudioContext {
      override async close() {
        state.closedMeters++;
        await super.close();
      }
    }
    Object.defineProperty(window, "AudioContext", { value: MeterContext });
    navigator.mediaDevices.getUserMedia = async () => {
      state.microphoneRequests++;
      const context = new AudioContext();
      await context.resume();
      const oscillator = context.createOscillator();
      oscillator.frequency.value = 440;
      const gain = context.createGain();
      gain.gain.value = 0;
      const output = context.createMediaStreamDestination();
      oscillator.connect(gain).connect(output);
      oscillator.start();
      const [track] = output.stream.getAudioTracks();
      const stop = track.stop.bind(track);
      track.stop = () => {
        stop();
        void context.close();
      };
      state.signal.gain = gain;
      state.signal.track = track;
      return output.stream;
    };
  });
  let uploads = 0;
  await page.route("**/api/v1/voice/transcriptions", route => {
    uploads++;
    return route.fulfill({ json: reply() });
  });
  await chat(page);

  const mic = page.getByRole("button", { name: "Record", exact: true });
  await expect(mic.locator("+ button")).toHaveAccessibleName("Send");
  const spectrum = page.getByTestId("voice-spectrum");
  await expect(spectrum).toHaveCount(0);
  await mic.click();
  await expect(spectrum).toBeVisible();
  expect(await spectrum.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  const scales = () => spectrum.locator("span").evaluateAll(
    bars => bars.map(bar => new DOMMatrix(getComputedStyle(bar).transform).d),
  );
  await expect.poll(async () => Math.max(...await scales())).toBeLessThan(0.1);
  await page.evaluate(() => {
    const state = window as unknown as { signal: { gain: GainNode } };
    state.signal.gain.gain.value = 0.5;
  });
  await expect.poll(async () => Math.max(...await scales())).toBeGreaterThan(0.7);
  const sound = await scales();
  expect(Math.min(...sound)).toBeLessThan(0.2);
  expect(uploads).toBe(0);

  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(spectrum).toHaveCount(0);
  const resources = await page.evaluate(() => {
    const state = window as unknown as {
      microphoneRequests: number;
      closedMeters: number;
      signal: { track: MediaStreamTrack };
    };
    return [state.microphoneRequests, state.closedMeters, state.signal.track.readyState];
  });
  expect(resources).toEqual([1, 1, "ended"]);
  expect(uploads).toBe(0);
});

test("keyboard recording opens an editable transcript and only explicit Send reaches chat", async ({ page }) => {
  await fakeMicrophone(page);
  let uploads = 0;
  const sends: string[] = [];
  await page.route("**/api/v1/voice/transcriptions", route => {
    uploads++;
    expect(route.request().headers()["content-type"]).toContain("multipart/form-data; boundary=");
    expect(route.request().postData()).toContain("synthetic-audio");
    expect(route.request().postData()).toMatch(/name="language"\r\n\r\ngujarati/);
    return route.fulfill({ json: { ...reply(), language: "gu-IN" } });
  });
  await page.route("**/messages/stream", route => {
    sends.push(route.request().postDataJSON().input.text);
    return route.fulfill({ status: 503 });
  });
  await chat(page);
  expect(await stats(page)).toEqual([0, 0]);
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Previous typed draft");
  await page.getByRole("combobox", { name: "Recording language" }).selectOption("gujarati");
  await page.getByRole("button", { name: "Record", exact: true }).press("Enter");
  await expect(page.getByText("Recording… up to 45 seconds")).toBeVisible();
  await page.getByRole("button", { name: "Stop and transcribe" }).press("Enter");
  await expect(message).toHaveValue(TRANSCRIPT);
  await expect(message).toBeFocused();
  expect(await stats(page)).toEqual([1, 1]);
  expect(sends).toEqual([]);
  expect(uploads).toBe(1);
  await message.fill("Spent ₹320 on dinner.");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => sends).toEqual(["Spent ₹320 on dinner."]);
  await expect(message).toHaveValue("Previous typed draft");
  await expect(page.getByRole("combobox", { name: "Recording language" })).toHaveValue("gujarati");
});

test("mobile cancel, re-record, and retry keep typed chat and the draft usable", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await fakeMicrophone(page);
  let uploads = 0;
  await page.route("**/api/v1/voice/transcriptions", route => {
    uploads++;
    if (uploads === 1) {
      return route.fulfill({ status: 503, json: {
        error: { code: "voice_timeout", message: "Sanitized upstream failure" },
      } });
    }
    return route.fulfill({ json: reply() });
  });
  await chat(page);
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Do not lose this draft");
  const record = page.getByRole("button", { name: "Record", exact: true });
  await record.click();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(await stats(page)).toEqual([1, 1]);
  expect(uploads).toBe(0);
  await record.click();
  await page.getByRole("button", { name: "Stop and transcribe" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Transcription took too long" })).toBeVisible();
  await expect(message).toHaveValue("Do not lose this draft");
  await page.getByRole("button", { name: "Retry transcription" }).click();
  await expect(message).toHaveValue(TRANSCRIPT);
  expect(await stats(page)).toEqual([2, 2]);
  expect(uploads).toBe(2);
  await page.getByRole("button", { name: "Discard transcript" }).click();
  await expect(message).toHaveValue("Do not lose this draft");
  expect(await page.locator("form").last().evaluate(form => form.scrollWidth <= form.clientWidth)).toBe(true);
});

for (const [mode, warning] of [
  ["deny", "Allow microphone access"],
  ["unsupported", "This browser cannot record here"],
  ["oversized", "Record a shorter clip"],
] as const) {
  test(`${mode} feedback leaves the typed composer available`, async ({ page }) => {
    await fakeMicrophone(page, mode);
    await chat(page);
    await page.getByRole("button", { name: "Record", exact: true }).click();
    await expect(page.getByRole("alert").filter({ hasText: warning })).toBeVisible();
    await expect(page.getByRole("button", { name: "Re-record" })).toBeVisible();
    await page.getByRole("textbox", { name: "Message" }).fill("I can still type.");
    await expect(page.getByRole("button", { name: "Send", exact: true })).toBeEnabled();
    expect(await stats(page)).toEqual(mode === "unsupported" ? [0, 0] : [1, mode === "oversized" ? 1 : 0]);
  });
}

test("duration timer stops recording and releases the microphone", async ({ page }) => {
  await page.clock.install();
  await fakeMicrophone(page);
  await page.route("**/api/v1/voice/transcriptions", route => route.fulfill({ json: reply() }));
  await chat(page);
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await expect(page.getByRole("button", { name: "Stop and transcribe" })).toBeVisible();
  await page.clock.fastForward(45_000);
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue(TRANSCRIPT);
  expect(await stats(page)).toEqual([1, 1]);
});

test("offline mode keeps typed chat available and avoids asking for the microphone", async ({ page }) => {
  await fakeMicrophone(page);
  await chat(page);
  await page.evaluate(() => Object.defineProperty(navigator, "onLine", { value: false }));
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Reconnect to the internet" })).toBeVisible();
  expect(await stats(page)).toEqual([0, 0]);
});

test("disabled voice offers only normal chat input", async ({ page }) => {
  await fakeMicrophone(page);
  await chat(page, false);
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Recording language" })).toHaveCount(0);
  expect(await stats(page)).toEqual([0, 0]);
});
