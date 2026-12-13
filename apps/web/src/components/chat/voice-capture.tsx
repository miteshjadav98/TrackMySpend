import { Mic, Square } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { voiceCopy, type VoiceError, type VoiceLanguage, type RecordingLanguage, type SpokenLanguage } from "@/components/chat/voice-copy";
import { VoiceSpectrum } from "@/components/chat/voice-spectrum";
import { Button } from "@/components/ui/button";
import { api, ApiError, unwrap } from "@/lib/api";

const MIME_TYPES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4;codecs=mp4a.40.2", "audio/mp4"];
const MAX_BYTES = 8_000_000;
// Leave a little room for codecs that pad the last audio frame.
const RECORDING_TIMEOUT_MS = 44_500;
const UPLOAD_TIMEOUT_MS = 55_000;

type Phase =
  | { name: "idle" | "requesting" | "transcribing" }
  | { name: "recording"; analyser?: AnalyserNode }
  | { name: "error"; error: VoiceError; canRetry?: boolean };

interface Recording {
  language: RecordingLanguage;
  recorder?: MediaRecorder;
  stream?: MediaStream;
  onEnd?: () => void;
  audioContext?: AudioContext;
  audioSource?: MediaStreamAudioSourceNode;
  timer?: number;
  clip?: Blob;
  upload?: AbortController;
}

function releaseMicrophone(recording: Recording) {
  window.clearTimeout(recording.timer);
  recording.onEnd?.();
  recording.onEnd = undefined;
  recording.audioSource?.disconnect();
  void recording.audioContext?.close().catch(() => undefined);
  recording.audioSource = undefined;
  recording.audioContext = undefined;
  const recorder = recording.recorder;
  if (recorder) {
    recorder.ondataavailable = null;
    recorder.onstop = null;
    recorder.onerror = null;
    if (recorder.state !== "inactive") recorder.stop();
  }
  recording.stream?.getTracks().forEach(track => track.stop());
  recording.recorder = undefined;
  recording.stream = undefined;
}

export function transcriptionError(error: unknown): VoiceError {
  if (!(error instanceof ApiError)) return "failure";
  if (error.status === 0 && !navigator.onLine) return "offline";
  if (error.status === 401 || error.status === 403) return "signIn";
  if (error.status === 429 || error.code === "voice_quota") return "quota";
  if (error.status === 413 || error.code === "voice_limit") return "limit";
  if (error.code === "voice_audio") return "audio";
  if (error.code === "voice_language") return "detection";
  if (error.code === "voice_empty") return "empty";
  if (error.code === "voice_timeout") return "timeout";
  return "failure";
}

function keepClip(error: VoiceError) {
  return error === "offline" || error === "timeout" || error === "quota" ||
    error === "failure" || error === "signIn";
}

export function uploadClip(clip: Blob, selected: RecordingLanguage, signal: AbortSignal) {
  return unwrap(api.POST("/api/v1/voice/transcriptions", {
    body: { audio: "recording", language: selected },
    bodySerializer: ({ language }) => {
      const form = new FormData();
      form.set("audio", clip, "recording");
      form.set("language", language);
      return form;
    },
    signal,
  }));
}

export function VoiceCapture({
  enabled,
  assistantLanguage,
  recordingLanguage,
  onLanguageLock,
  onTranscript,
  onRecordingStart,
  onRecordingEnd,
  children,
}: {
  enabled: boolean;
  assistantLanguage: VoiceLanguage;
  recordingLanguage: RecordingLanguage;
  onLanguageLock: (locked: boolean) => void;
  onTranscript: (transcript: string, detectedLanguage: SpokenLanguage | null, retryClip?: Blob) => void;
  onRecordingStart?: () => void;
  onRecordingEnd?: () => void;
  children: (control?: ReactNode, spectrum?: ReactNode) => ReactNode;
}) {
  const [phase, setPhase] = useState<Phase>({ name: "idle" });
  const current = useRef<Recording | null>(null);
  const copy = voiceCopy[assistantLanguage];

  const discard = useCallback(() => {
    const recording = current.current;
    current.current = null;
    if (recording) {
      releaseMicrophone(recording);
      recording.upload?.abort();
      recording.clip = undefined;
    }
    setPhase({ name: "idle" });
  }, []);

  useEffect(() => discard, [discard, enabled]);

  async function transcribe(recording: Recording) {
    const clip = recording.clip;
    if (!clip || current.current !== recording || recording.upload) return;
    if (!navigator.onLine) {
      setPhase({ name: "error", error: "offline", canRetry: true });
      return;
    }
    const upload = new AbortController();
    const timer = window.setTimeout(() => upload.abort(), UPLOAD_TIMEOUT_MS);
    recording.upload = upload;
    setPhase({ name: "transcribing" });
    try {
      const result = await uploadClip(clip, recording.language, upload.signal);
      if (current.current !== recording) return;
      discard();
      const detected = recording.language === "auto" ? result.language : null;
      onTranscript(result.transcript, detected, detected && detected !== "gu-IN" ? clip : undefined);
    } catch (error) {
      if (current.current !== recording) return;
      const reason = upload.signal.aborted ? "timeout" : transcriptionError(error);
      const canRetry = keepClip(reason);
      if (!canRetry) discard();
      setPhase({ name: "error", error: reason, canRetry });
    } finally {
      window.clearTimeout(timer);
      recording.upload = undefined;
    }
  }

  async function record() {
    discard();
    if (!navigator.onLine) {
      setPhase({ name: "error", error: "offline" });
      return;
    }
    const mime = typeof MediaRecorder !== "undefined" && typeof MediaRecorder.isTypeSupported === "function"
      ? MIME_TYPES.find(type => MediaRecorder.isTypeSupported(type))
      : undefined;
    if (!navigator.mediaDevices?.getUserMedia || !mime) {
      setPhase({ name: "error", error: "unsupported" });
      return;
    }
    const recording: Recording = { language: recordingLanguage, onEnd: onRecordingEnd };
    onRecordingStart?.();
    current.current = recording;
    setPhase({ name: "requesting" });
    try {
      // Unlock audio during the click, before the browser asks for permission.
      recording.audioContext = new AudioContext();
      void recording.audioContext.resume().catch(() => undefined);
    } catch {
      // The recorder also works in browsers without Web Audio.
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: { ideal: 1 } } });
      if (current.current !== recording) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      recording.stream = stream;
      let analyser: AnalyserNode | undefined;
      if (recording.audioContext) {
        try {
          const source = recording.audioContext.createMediaStreamSource(stream);
          const spectrum = recording.audioContext.createAnalyser();
          spectrum.fftSize = 2048;
          spectrum.smoothingTimeConstant = 0.55;
          source.connect(spectrum);
          recording.audioSource = source;
          analyser = spectrum;
        } catch {
          // A visualization failure does not interrupt dictation.
        }
      }
      const recorder = new MediaRecorder(stream, { mimeType: mime, audioBitsPerSecond: 48_000 });
      recording.recorder = recorder;
      const chunks: Blob[] = [];
      let size = 0;
      recorder.ondataavailable = ({ data }) => {
        if (current.current !== recording || !data.size) return;
        size += data.size;
        if (size > MAX_BYTES) {
          discard();
          setPhase({ name: "error", error: "limit" });
          return;
        }
        chunks.push(data);
      };
      recorder.onerror = () => {
        discard();
        setPhase({ name: "error", error: "microphone" });
      };
      recorder.onstop = () => {
        if (current.current !== recording) return;
        releaseMicrophone(recording);
        if (!size) {
          discard();
          setPhase({ name: "error", error: "empty" });
          return;
        }
        recording.clip = new Blob(chunks, { type: recorder.mimeType || mime });
        chunks.length = 0;
        void transcribe(recording);
      };
      recorder.start(250);
      recording.timer = window.setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, RECORDING_TIMEOUT_MS);
      setPhase({ name: "recording", analyser });
    } catch (error) {
      if (current.current !== recording) return;
      discard();
      const denied = error instanceof DOMException &&
        (error.name === "NotAllowedError" || error.name === "SecurityError");
      setPhase({ name: "error", error: denied ? "permission" : "microphone" });
    }
  }

  const active = phase.name === "requesting" || phase.name === "recording" || phase.name === "transcribing";
  const hasClip = phase.name === "error" && phase.canRetry;
  const locked = !enabled || active || Boolean(hasClip);
  useEffect(() => { onLanguageLock(locked); }, [locked, onLanguageLock]);
  const status = phase.name !== "idle" && phase.name !== "error" ? copy[phase.name] : "";
  const recording = phase.name === "recording";
  const micLabel = recording ? copy.finish : phase.name === "error" ? copy.again : copy.record;
  const mic = (
    <button
      type="button"
      aria-label={micLabel}
      title={micLabel}
      aria-disabled={active && !recording}
      className={`flex size-9 shrink-0 items-center justify-center rounded-[10px] transition-colors focus-visible:outline-2 focus-visible:outline-sky-deep aria-disabled:opacity-50 ${recording ? "bg-sky-wash text-sky-deep hover:bg-sky/25" : "text-ink-soft hover:bg-paper hover:text-ink"}`}
      onClick={() => {
        if (active && !recording) return;
        if (!recording) {
          void record();
          return;
        }
        const recorder = current.current?.recorder;
        if (recorder?.state === "recording") recorder.stop();
      }}
    >
      {recording ? <Square aria-hidden className="size-4" /> : <Mic aria-hidden className="size-[19px]" />}
    </button>
  );
  const spectrum = phase.name === "recording" && phase.analyser
    ? <VoiceSpectrum analyser={phase.analyser} />
    : undefined;

  return (
    <>
      {children(enabled ? mic : undefined, enabled ? spectrum : undefined)}
      {enabled && phase.name !== "idle" ? (
        <div className="mx-auto mt-2 max-w-3xl">
          <div className="flex flex-wrap items-center gap-2">
            {hasClip ? (
              <Button size="sm" onClick={() => current.current && void transcribe(current.current)}>
                {copy.retry}
              </Button>
            ) : null}
            {active || hasClip ? (
              <Button size="sm" variant="ghost" onClick={discard}>{copy.cancel}</Button>
            ) : null}
          </div>
          <p role="status" className={status ? "mt-1 text-xs text-ink-soft" : "sr-only"}>{status}</p>
          {phase.name === "error" ? (
            <p role="alert" className="mt-1 text-xs text-danger">{copy[phase.error]}</p>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
