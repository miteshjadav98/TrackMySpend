"use client";

import { SendHorizontal, Square } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { type FormEvent, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { VoiceCapture } from "@/components/chat/voice-capture";
import { voiceCopy, type VoiceLanguage } from "@/components/chat/voice-copy";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { useMe } from "@/lib/queries";
export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  working,
  answering,
  focusSignal,
}: {
  value: string;
  onChange: (value: string) => void;
  onSend: (text: string) => void;
  onStop: () => void;
  working: boolean;
  answering: boolean;
  focusSignal: number;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [transcript, setTranscript] = useState<string | null>(null);
  const [recordingLanguage, setRecordingLanguage] = useState<VoiceLanguage | null>(null);
  const assistantLanguage = useMe().data?.profile.assistantLanguage ?? "english";
  const voice = useQuery({
    queryKey: ["voice-config"],
    queryFn: () => unwrap(api.GET("/api/v1/voice/config")),
    staleTime: 30_000,
    retry: false,
  });
  const copy = voiceCopy[assistantLanguage];
  const message = transcript ?? value;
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

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const text = message.trim();
    if (!text || working) return;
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
          onChange={(event) => (reviewing ? setTranscript : onChange)(event.target.value)}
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
            disabled={!message.trim()}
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
    <form onSubmit={submit} className="border-t border-line bg-surface px-4 py-3 md:px-8">
      <VoiceCapture
        enabled={!reviewing && voice.data?.enabled === true}
        assistantLanguage={assistantLanguage}
        recordingLanguage={recordingLanguage ?? assistantLanguage}
        onLanguageChange={setRecordingLanguage}
        onTranscript={setTranscript}
      >
        {input}
      </VoiceCapture>
      {reviewing ? (
        <div className="mx-auto mt-2 flex max-w-3xl flex-wrap items-center gap-2">
          <p id="voice-review" role="status" className="text-xs text-ink-soft">
            {copy.review}{value ? ` ${copy.restore}` : ""}
          </p>
          <Button size="sm" variant="ghost" onClick={() => {
            setTranscript(null);
            ref.current?.focus();
          }}>
            {copy.discard}
          </Button>
        </div>
      ) : null}
      <p className="mx-auto mt-1.5 max-w-3xl text-center text-xs text-ink-faint">
        Amounts and totals come from your saved entries. Check a saved entry if something looks off.
      </p>
    </form>
  );
}
