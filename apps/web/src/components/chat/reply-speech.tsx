"use client";

import type { MessageView, ProfileView } from "@moneymoney/contracts";
import { Square, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { api, ApiError, newKey, unwrap } from "@/lib/api";
import { useMe, useVoiceConfig } from "@/lib/queries";

type Language = ProfileView["assistantLanguage"];
type SpeechError = "unavailable" | "timeout" | "quota" | "tooLong" | "offline" | "signIn" | "playback";
type SpeechState =
  | { messageId: string; status: "loading" | "playing" | "blocked" }
  | { messageId: string; status: "error"; reason: SpeechError };

const speechCopy = {
  english: {
    speak: "Speak replies",
    read: "Read aloud",
    play: "Play audio",
    stop: "Stop audio",
    loading: "Preparing audio…",
    blocked: "Playback needs your permission. Select Play audio to hear this reply.",
    unavailable: "Audio is unavailable for this reply. Try Read aloud again.",
    timeout: "Preparing audio took too long. Try Read aloud again.",
    quota: "Speech is busy. Wait a moment and try again.",
    tooLong: "This reply is too long to read aloud.",
    offline: "Reconnect to the internet to read this reply aloud.",
    signIn: "Sign in again to read replies aloud.",
    playback: "The audio couldn’t play. Try Read aloud again.",
  },
  hinglish: {
    speak: "Replies bolkar sunayein",
    read: "Bolkar sunayein",
    play: "Audio chalayein",
    stop: "Audio rokein",
    loading: "Audio taiyaar ho raha hai…",
    blocked: "Audio sunne ke liye Audio chalayein chunein.",
    unavailable: "Is reply ka audio unavailable hai. Phir se try karein.",
    timeout: "Audio taiyaar hone mein zyada waqt laga. Phir se try karein.",
    quota: "Speech abhi busy hai. Thodi der baad phir try karein.",
    tooLong: "Yeh reply bolkar sunane ke liye bahut lamba hai.",
    offline: "Audio sunne ke liye internet se dobara connect karein.",
    signIn: "Reply sunne ke liye phir se sign in karein.",
    playback: "Audio nahi chal paya. Phir se try karein.",
  },
  gujarati: {
    speak: "જવાબો બોલીને સંભળાવો",
    read: "બોલીને સંભળાવો",
    play: "ઑડિયો ચલાવો",
    stop: "ઑડિયો અટકાવો",
    loading: "ઑડિયો તૈયાર થઈ રહ્યો છે…",
    blocked: "આ જવાબ સાંભળવા ઑડિયો ચલાવો પસંદ કરો.",
    unavailable: "આ જવાબનો ઑડિયો ઉપલબ્ધ નથી. ફરી પ્રયાસ કરો.",
    timeout: "ઑડિયો તૈયાર થવામાં વધારે સમય લાગ્યો. ફરી પ્રયાસ કરો.",
    quota: "વાણી સેવા વ્યસ્ત છે. થોડી વાર પછી ફરી પ્રયાસ કરો.",
    tooLong: "આ જવાબ બોલીને સંભળાવવા માટે ઘણો લાંબો છે.",
    offline: "જવાબ સાંભળવા ઇન્ટરનેટ સાથે ફરી જોડાઓ.",
    signIn: "જવાબો સાંભળવા ફરી સાઇન ઇન કરો.",
    playback: "ઑડિયો ચાલી શક્યો નહીં. ફરી પ્રયાસ કરો.",
  },
} satisfies Record<Language, Record<SpeechError | "speak" | "read" | "play" | "stop" | "loading" | "blocked", string>>;

interface Playback {
  messageId: string;
  controller: AbortController;
  timer?: number;
  audio?: HTMLAudioElement;
  objectUrl?: string;
}

const AUDIO_REQUEST_MS = 35_000;

export function canReadReply(message: MessageView | null | undefined): message is MessageView {
  return Boolean(
    message?.role === "assistant" && message.status === "completed" && message.content.trim(),
  );
}

function requestError(error: unknown): SpeechError {
  if (!(error instanceof ApiError)) return "unavailable";
  if (error.status === 401 || error.status === 403) return "signIn";
  if (error.status === 413 || error.code === "speech_output_too_long") return "tooLong";
  if (error.status === 429 || error.code === "voice_quota") return "quota";
  if (error.code === "voice_timeout") return "timeout";
  return error.status === 0 && !navigator.onLine ? "offline" : "unavailable";
}

/** Own one short-lived playback request and audio element for the active conversation. */
export function useReplySpeech(conversationId: string) {
  const enabled = useVoiceConfig().data?.speechOutputEnabled === true;
  const language = useMe().data?.profile.assistantLanguage ?? "english";
  const [speakReplies, setSpeakReplies] = useState(false);
  const [state, setState] = useState<SpeechState | null>(null);
  const active = useRef<Playback | null>(null);
  const optedIn = useRef(false);
  const recording = useRef(false);

  const release = useCallback(() => {
    const item = active.current;
    active.current = null;
    if (!item) return;
    window.clearTimeout(item.timer);
    item.controller.abort();
    if (item.audio) {
      item.audio.onended = null;
      item.audio.onerror = null;
      item.audio.pause();
      item.audio.removeAttribute("src");
      item.audio.load();
    }
    if (item.objectUrl) URL.revokeObjectURL(item.objectUrl);
  }, []);

  const stop = useCallback(() => {
    release();
    setState(null);
  }, [release]);

  useEffect(() => {
    const onHidden = () => {
      if (document.hidden) stop();
    };
    document.addEventListener("visibilitychange", onHidden);
    window.addEventListener("pagehide", stop);
    return () => {
      document.removeEventListener("visibilitychange", onHidden);
      window.removeEventListener("pagehide", stop);
      stop();
    };
  }, [conversationId, enabled, stop]);

  const fail = useCallback((item: Playback, reason: SpeechError) => {
    if (active.current !== item) return;
    release();
    setState({ messageId: item.messageId, status: "error", reason });
  }, [release]);

  const play = useCallback(async (item: Playback) => {
    if (active.current !== item || !item.audio) return;
    try {
      await item.audio.play();
      if (active.current === item) setState({ messageId: item.messageId, status: "playing" });
    } catch (error) {
      if (active.current !== item) return;
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        // Keep the clip so a direct user gesture can start it without a second provider call.
        setState({ messageId: item.messageId, status: "blocked" });
      } else {
        fail(item, "playback");
      }
    }
  }, [fail]);

  const requestAudio = useCallback(async (messageId: string) => {
    stop();
    if (recording.current || document.hidden) return;
    const item: Playback = { messageId, controller: new AbortController() };
    active.current = item;
    setState({ messageId, status: "loading" });
    item.timer = window.setTimeout(() => fail(item, "timeout"), AUDIO_REQUEST_MS);
    try {
      const audio = await unwrap(api.POST("/api/v1/voice/messages/{message_id}/speech", {
        params: { path: { message_id: messageId } },
        headers: { Accept: "audio/mpeg", "X-Request-ID": newKey() },
        parseAs: "blob",
        signal: item.controller.signal,
      }));
      if (active.current !== item) return;
      window.clearTimeout(item.timer);
      if (!audio.size || audio.type.split(";")[0] !== "audio/mpeg") {
        fail(item, "unavailable");
        return;
      }
      item.objectUrl = URL.createObjectURL(audio);
      item.audio = new Audio(item.objectUrl);
      item.audio.onended = () => { if (active.current === item) stop(); };
      item.audio.onerror = () => fail(item, "playback");
      await play(item);
    } catch (error) {
      fail(item, requestError(error));
    }
  }, [fail, play, stop]);

  const speakNewReply = useCallback((messageId: string) => {
    if (enabled && optedIn.current && !recording.current && !document.hidden) {
      void requestAudio(messageId);
    }
  }, [enabled, requestAudio]);

  function act(messageId: string) {
    if (state?.messageId === messageId && active.current) {
      if (state.status === "blocked") {
        setState({ messageId, status: "loading" });
        void play(active.current);
      } else {
        stop();
      }
      return;
    }
    void requestAudio(messageId);
  }

  function toggleReplies() {
    optedIn.current = !optedIn.current;
    setSpeakReplies(optedIn.current);
    if (!optedIn.current) stop();
  }

  function onRecordingStart() {
    recording.current = true;
    stop();
  }

  function onRecordingEnd() {
    recording.current = false;
  }

  return {
    enabled, language, speakReplies, state, act, stop, speakNewReply, toggleReplies,
    onRecordingStart, onRecordingEnd,
  };
}

export function SpeakRepliesButton({
  language,
  pressed,
  onClick,
}: {
  language: Language;
  pressed: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      size="sm"
      variant="ghost"
      aria-label={speechCopy[language].speak}
      title={speechCopy[language].speak}
      aria-pressed={pressed}
      className={pressed ? "bg-sky-wash text-sky-deep" : ""}
      icon={<Volume2 className="size-4" aria-hidden />}
      onClick={onClick}
    >
      <span className="hidden lg:inline">{speechCopy[language].speak}</span>
    </Button>
  );
}

export function ReplySpeechButton({
  language,
  state,
  onClick,
}: {
  language: Language;
  state: SpeechState | null;
  onClick: () => void;
}) {
  const copy = speechCopy[language];
  const stopping = state?.status === "loading" || state?.status === "playing";
  const action = stopping ? copy.stop : state?.status === "blocked" ? copy.play : copy.read;
  return (
    <div className="mt-1">
      <Button
        size="sm"
        variant="ghost"
        className="-ml-3"
        icon={stopping ? <Square className="size-3.5" aria-hidden /> : <Volume2 className="size-4" aria-hidden />}
        onClick={onClick}
      >
        {action}
      </Button>
      {state?.status === "loading" ? <p role="status" className="text-xs text-ink-soft">{copy.loading}</p> : null}
      {state?.status === "blocked" ? <p role="status" className="text-xs text-ink-soft">{copy.blocked}</p> : null}
      {state?.status === "error" ? <p role="alert" className="text-xs text-danger">{copy[state.reason]}</p> : null}
    </div>
  );
}
