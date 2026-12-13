"use client";

import { SendHorizontal, Square } from "lucide-react";
import { type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { VoiceCapture, transcriptionError, uploadClip } from "@/components/chat/voice-capture";
import { spokenLanguageNames, voiceCopy, type RecordingLanguage, type SpokenLanguage, type VoiceError } from "@/components/chat/voice-copy";
import { Button } from "@/components/ui/button";
import { useMe, useVoiceConfig } from "@/lib/queries";

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  working,
  answering,
  focusSignal,
  recordingLanguage,
  onLanguageLock,
  onRecordingStart,
  onRecordingEnd,
}: {
  value: string;
  onChange: (value: string) => void;
  onSend: (text: string) => void;
  onStop: () => void;
  working: boolean;
  answering: boolean;
  focusSignal: number;
  recordingLanguage: RecordingLanguage;
  onLanguageLock: (locked: boolean) => void;
  onRecordingStart?: () => void;
  onRecordingEnd?: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [transcript, setTranscript] = useState<{ text: string; language: SpokenLanguage | null; retryClip?: Blob } | null>(null);
  const retry = useRef<AbortController | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<VoiceError | null>(null);
  const assistantLanguage = useMe().data?.profile.assistantLanguage ?? "english";
  const voice = useVoiceConfig();
  const copy = voiceCopy[assistantLanguage];
  const message = transcript?.text ?? value;
  const reviewing = transcript !== null;

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 180)}px`;
  }, [message]);

  useEffect(() => {
    if (reviewing) ref.current?.focus();
  }, [reviewing]);

  useEffect(() => {
    if (focusSignal === 0) return;
    const element = ref.current;
    element?.focus();
    element?.setSelectionRange(element.value.length, element.value.length);
  }, [focusSignal]);

  useEffect(() => () => retry.current?.abort(), []);

  async function retryGujarati() {
    if (!transcript?.retryClip || retry.current) return;
    const controller = new AbortController();
    retry.current = controller;
    setRetrying(true);
    setRetryError(null);
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(55_000)]);
      const result = await uploadClip(transcript.retryClip, "gujarati", signal);
      if (!controller.signal.aborted) setTranscript({ text: result.transcript, language: null });
    } catch (error) {
      if (!controller.signal.aborted) setRetryError(transcriptionError(error));
    } finally {
      if (retry.current === controller) {
        retry.current = null;
        setRetrying(false);
      }
    }
  }

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const text = message.trim();
    if (!text || working || retry.current) return;
    onSend(text);
    if (reviewing) {
      setTranscript(null);
      onChange(value);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  const input = (mic?: ReactNode, spectrum?: ReactNode) => (
    <div className="mx-auto max-w-3xl rounded-[14px] border border-line-strong bg-surface px-3 py-2 transition-colors focus-within:border-sky-deep focus-within:ring-2 focus-within:ring-sky/25">
      {spectrum ? <div className="mb-1.5">{spectrum}</div> : null}
      <div className="flex items-end gap-1.5">
        <label htmlFor="composer" className="sr-only">
          Message
        </label>
        <textarea
          ref={ref}
          id="composer"
          rows={1}
          value={message}
          readOnly={retrying}
          onChange={(event) => {
            const text = event.target.value;
            if (transcript) setTranscript({ text, language: transcript.language });
            else onChange(text);
          }}
          onKeyDown={onKeyDown}
          aria-describedby={reviewing ? "voice-review" : undefined}
          maxLength={2000}
          placeholder={
            answering
              ? "Pick an option above, or type your answer"
              : "Spent ₹350 on dinner yesterday, UPI"
          }
          className="max-h-[180px] min-h-[28px] min-w-0 flex-1 resize-none bg-transparent py-1 text-[15px] leading-relaxed placeholder:text-ink-faint focus:outline-none"
        />
        {mic}
        {working ? (
          <button
            type="button"
            onClick={onStop}
            className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-paper text-ink-soft hover:bg-sky-wash"
            aria-label="Stop waiting for this reply"
            title="Stop waiting"
          >
            <Square className="size-4" aria-hidden />
          </button>
        ) : (
          <button
            type="submit"
            disabled={!message.trim() || retrying}
            className="flex size-9 shrink-0 items-center justify-center rounded-[10px] bg-sky-fill text-white transition-colors hover:bg-sky-press disabled:bg-line-strong"
            aria-label="Send"
          >
            <SendHorizontal className="size-4" aria-hidden />
          </button>
        )}
      </div>
    </div>
  );

  return (
    <form onSubmit={submit} className="shrink-0 bg-surface px-3 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))] md:px-8">
      <VoiceCapture
        enabled={!reviewing && voice.data?.enabled === true}
        assistantLanguage={assistantLanguage}
        recordingLanguage={recordingLanguage}
        onRecordingStart={onRecordingStart}
        onRecordingEnd={onRecordingEnd}
        onLanguageLock={onLanguageLock}
        onTranscript={(text, language, retryClip) => {
          setRetryError(null);
          setTranscript({ text, language, retryClip });
        }}
      >
        {input}
      </VoiceCapture>
      {reviewing ? (
        <div className="mx-auto mt-2 flex max-w-3xl flex-wrap items-center gap-2">
          <p id="voice-review" role="status" className="text-xs text-ink-soft">
            {transcript.language ? `${copy.detected} · ${spokenLanguageNames[transcript.language]}. ` : ""}
            {copy.review}{value ? ` ${copy.restore}` : ""}
          </p>
          {transcript.retryClip ? (
            <Button size="sm" busy={retrying} onClick={retryGujarati}>{copy.retryGujarati}</Button>
          ) : null}
          {retryError && transcript.retryClip ? <p role="alert" className="text-xs text-danger">{copy[retryError]}</p> : null}
          <Button size="sm" variant="ghost" onClick={() => {
            retry.current?.abort();
            retry.current = null;
            setRetrying(false);
            setTranscript(null);
            ref.current?.focus();
          }}>
            {copy.discard}
          </Button>
        </div>
      ) : null}
    </form>
  );
}
