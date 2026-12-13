/** Drive the recorder and composer with synthetic audio and a stub transcription API. */
import { expect, test, type Page } from "@playwright/test";
import type { ConversationDetail, MessageView } from "@moneymoney/contracts";
import { mockApp } from "./fixtures/reports";

const ID = "01940000-0000-7000-8000-000000000010";
const CREATED = "2026-11-24T06:00:00Z";
const TRANSCRIPT = "Spent ₹350 on dinner.";
const SAVED_REPLY: MessageView = {
  id: "01940000-0000-7000-8000-000000000011", role: "assistant", content: "Saved ₹350.00.",
  ui: [], status: "completed", replyToId: null, clientMessageId: null, createdAt: CREATED,
};

test.beforeEach(async ({ page }) => {
  await mockApp(page);
});

async function chat(page: Page, enabled = true, speechOutputEnabled = false) {
  const detail: ConversationDetail = {
    conversation: { id: ID, title: "Voice test", status: "active", createdAt: CREATED, lastMessageAt: CREATED },
    messages: speechOutputEnabled ? [SAVED_REPLY] : [],
    hasMoreMessages: false, pendingInteraction: null, suggestions: [],
  };
  await page.route("**/api/v1/voice/config", route => route.fulfill({ json: { enabled, speechOutputEnabled } }));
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

async function fakePlayback(page: Page, blockFirstPlay = false) {
  await page.addInitScript(blockFirstPlay => {
    // Use an audio element without a source so stub MP3 bytes never reach the decoder.
    Object.defineProperty(window, "Audio", {
      value: function Audio() { return document.createElement("audio"); },
    });
    let attempts = 0;
    HTMLMediaElement.prototype.play = async () => {
      if (++attempts === 1 && blockFirstPlay) {
        throw new DOMException("Gesture required", "NotAllowedError");
      }
    };
  }, blockFirstPlay);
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
    state.signal.gain.gain.value = 0.05;
  });
  await expect.poll(async () => {
    const sound = await scales();
    return Math.max(...sound) > 0.7 && Math.max(...sound) - Math.min(...sound) > 0.5;
  }).toBe(true);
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
    expect(route.request().postData()).toMatch(/name="language"\r\n\r\nauto/);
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
  await expect(page.getByText("Detected language · English.", { exact: false })).toBeVisible();
  expect(await stats(page)).toEqual([2, 2]);
  expect(uploads).toBe(2);
  await page.getByRole("button", { name: "Discard transcript" }).click();
  await expect(message).toHaveValue("Do not lose this draft");
  expect(await page.locator("form").last().evaluate(form => form.scrollWidth <= form.clientWidth)).toBe(true);
});

test("blocked playback can be resumed without another request and recording stops it", async ({ page }) => {
  await fakeMicrophone(page);
  await fakePlayback(page, true);
  let requests = 0;
  await page.route(`**/api/v1/voice/messages/${SAVED_REPLY.id}/speech`, route => {
    requests++;
    expect(route.request().method()).toBe("POST");
    return route.fulfill({ contentType: "audio/mpeg", body: "synthetic mp3" });
  });
  await chat(page, true, true);

  await expect(page.getByRole("button", { name: "Speak replies" })).toHaveAttribute("aria-pressed", "false");
  const read = page.getByRole("button", { name: "Read aloud" });
  await expect(read).toBeVisible();
  expect(requests).toBe(0);
  await read.click();
  await page.getByRole("button", { name: "Play audio" }).click();
  await expect(page.getByRole("button", { name: "Stop audio" })).toBeVisible();
  expect(requests).toBe(1);

  await page.getByRole("button", { name: "Record", exact: true }).click();
  await expect(read).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop audio" })).toHaveCount(0);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
});

test("speak replies plays a new turn once and skips history and replays", async ({ page }) => {
  await fakePlayback(page);
  const spoken: string[] = [];
  await page.route("**/api/v1/voice/messages/*/speech", route => {
    spoken.push(new URL(route.request().url()).pathname.split("/").at(-2)!);
    return route.fulfill({ contentType: "audio/mpeg", body: "synthetic mp3" });
  });
  const newReply = { ...SAVED_REPLY, id: "01940000-0000-7000-8000-000000000012", content: "New reply" };
  const replayedReply = { ...newReply, id: "01940000-0000-7000-8000-000000000013", content: "Replayed reply" };
  await page.route("**/messages/stream", route => {
    const replayed = route.request().postDataJSON().input.text === "Retry turn";
    const result = { assistantMessage: replayed ? replayedReply : newReply, pendingInteraction: null, replayed };
    const event = `data: ${JSON.stringify({ type: "turn.completed", result })}\n\n`;
    return route.fulfill({ contentType: "text/event-stream", body: replayed ? event : event.repeat(2) });
  });
  await chat(page, true, true);
  await page.getByRole("button", { name: "Speak replies" }).click();
  expect(spoken).toEqual([]);

  const input = page.getByRole("textbox", { name: "Message" });
  const send = page.getByRole("button", { name: "Send", exact: true });
  await input.fill("Show my spending");
  await send.click();
  await expect(page.getByText("New reply", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop audio" })).toBeVisible();

  await input.fill("Retry turn");
  await send.click();
  await expect(page.getByText("Replayed reply", { exact: true })).toBeVisible();
  expect(spoken).toEqual([newReply.id]);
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

test("Gujarati correction reuses the clip and preserves the typed draft and Auto-detect", async ({ page }) => {
  await fakeMicrophone(page);
  const requests: string[] = [];
  await page.route("**/api/v1/voice/transcriptions", route => {
    const data = route.request().postData() ?? "";
    expect(data).toContain("synthetic-audio");
    requests.push(data.match(/name="language"\r\n\r\n(\w+)/)?.[1] ?? "");
    return route.fulfill({ json: requests.length === 1
      ? { ...reply(), transcript: "आज चाय के लिए", language: "hi-IN" }
      : { ...reply(), transcript: "આજે ચા માટે", language: "gu-IN" } });
  });
  await chat(page);
  const message = page.getByRole("textbox", { name: "Message" });
  await message.fill("Original draft");
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await page.getByRole("button", { name: "Stop and transcribe" }).click();
  await expect(message).toHaveValue("आज चाय के लिए");
  await page.getByRole("button", { name: "Retry in ગુજરાતી" }).click();
  await expect(message).toHaveValue("આજે ચા માટે");
  expect(requests).toEqual(["auto", "gujarati"]);
  expect(await stats(page)).toEqual([1, 1]);
  await page.getByRole("button", { name: "Discard transcript" }).click();
  await expect(message).toHaveValue("Original draft");
  await expect(page.getByRole("combobox", { name: "Recording language" })).toHaveValue("auto");
});

test("language and playback stay at the top and the idle composer hugs the bottom", async ({ page }) => {
  await fakeMicrophone(page);
  await chat(page, true, true);
  const header = page.getByRole("region", { name: "This month so far" });
  const language = header.getByRole("combobox", { name: "Recording language" });
  await expect(language).toHaveValue("auto");
  await expect(header.getByRole("button", { name: "Speak replies" })).toBeVisible();
  for (const width of [1200, 360]) {
    await page.setViewportSize({ width, height: 800 });
    const bounds = await language.boundingBox();
    expect(bounds!.x + bounds!.width).toBeGreaterThan(width - 55);
    expect(bounds!.y).toBeLessThan(42);
    const send = await page.getByRole("button", { name: "Send", exact: true }).boundingBox();
    expect(send!.y + send!.height).toBeGreaterThan(765);
    expect(await page.evaluate(() => document.body.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.getByRole("button", { name: "Record", exact: true }).click();
  await expect(language).toBeDisabled();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(language).toBeEnabled();
});
