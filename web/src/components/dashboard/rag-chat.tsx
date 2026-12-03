"use client";

import { useRef, useState } from "react";
import { Bot, Loader2, Play, Send, Sparkles, User } from "lucide-react";
import { apiErrorMessage } from "@/lib/api";
import type { MemoryAnswer, MemorySource } from "@/lib/types";
import { cn, formatClock } from "@/lib/utils";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  sources?: MemorySource[];
}

interface RagChatProps {
  onAsk: (question: string) => Promise<MemoryAnswer>;
  onPlayCitation: (noteId: string, seconds: number) => void;
  compact?: boolean;
  orgId?: string | null;
  className?: string;
}

const SUGGESTIONS = [
  "What decisions did we make this week?",
  "Which blockers keep recurring?",
  "Summarize commitments with a deadline.",
];

export function RagChat({
  onAsk,
  onPlayCitation,
  compact = false,
  orgId,
  className,
}: RagChatProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const idRef = useRef(0);

  const ask = async (value: string) => {
    const clean = value.trim();
    if (!clean || busy) return;

    idRef.current += 1;
    const userMessage: ChatMessage = {
      id: `u-${idRef.current}`,
      role: "user",
      text: clean,
    };
    setMessages((prev) => [...prev, userMessage]);
    setQuestion("");
    setBusy(true);
    setError(null);

    try {
      const answer = await onAsk(clean);
      idRef.current += 1;
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${idRef.current}`,
          role: "assistant",
          text: answer.answer,
          sources: answer.sources,
        },
      ]);
    } catch (askError) {
      setError(apiErrorMessage(askError));
    } finally {
      setBusy(false);
      requestAnimationFrame(() => {
        scrollRef.current?.scrollTo({
          top: scrollRef.current.scrollHeight,
          behavior: "smooth",
        });
      });
    }
  };

  return (
    <section
      className={cn(
        "flex flex-col rounded-2xl border border-slate-800/80 bg-slate-900/40",
        className,
      )}
    >
      <header className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-indigo-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            Cross-Meeting AI Memory
          </h2>
        </div>
        <span className="max-w-[45%] truncate text-[10px] text-slate-500">
          org: {orgId || "active workspace"}
        </span>
      </header>

      <div
        ref={scrollRef}
        className={cn(
          "flex-1 space-y-3 overflow-y-auto p-3",
          compact ? "max-h-64" : "max-h-[440px] min-h-48",
        )}
      >
        {messages.length === 0 ? (
          <div className="space-y-2 p-2">
            <p className="text-sm text-slate-400">
              Ask anything across your organization&apos;s meetings. Answers cite
              the exact audio moment.
            </p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => void ask(suggestion)}
                  className="rounded-full border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-indigo-400/60 hover:text-white"
                >
                  {suggestion}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {messages.map((message) => (
          <div
            key={message.id}
            className={cn(
              "flex gap-2",
              message.role === "user" ? "justify-end" : "justify-start",
            )}
          >
            {message.role === "assistant" ? (
              <span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-indigo-500/20 text-indigo-300">
                <Bot className="h-3.5 w-3.5" />
              </span>
            ) : null}
            <div
              className={cn(
                "max-w-[85%] rounded-xl px-3 py-2 text-sm leading-relaxed",
                message.role === "user"
                  ? "bg-indigo-500 text-white"
                  : "border border-slate-800 bg-slate-950/60 text-slate-200",
              )}
            >
              <p className="whitespace-pre-wrap">{message.text}</p>
              {message.sources && message.sources.length > 0 ? (
                <div className="mt-2 space-y-1.5 border-t border-slate-800 pt-2">
                  <div className="text-[10px] font-medium uppercase tracking-wide text-slate-500">
                    Audio citations
                  </div>
                  {message.sources.map((source, index) => (
                    <button
                      key={`${source.note_id}-${source.start_time}-${index}`}
                      type="button"
                      onClick={() =>
                        onPlayCitation(
                          source.note_id,
                          Number(source.start_time ?? 0),
                        )
                      }
                      className="flex w-full items-start gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-2 py-1.5 text-left transition hover:border-indigo-400/60"
                    >
                      <span className="mt-0.5 inline-flex items-center gap-1 font-mono text-[10px] text-indigo-300">
                        <Play className="h-2.5 w-2.5 fill-current" />
                        {formatClock(Number(source.start_time ?? 0))}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[11px] font-medium text-slate-300">
                          {source.note_title}
                        </span>
                        {source.text ? (
                          <span className="mt-0.5 line-clamp-2 block text-[11px] text-slate-500">
                            {source.text}
                          </span>
                        ) : null}
                      </span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
            {message.role === "user" ? (
              <span className="mt-1 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-700 text-slate-200">
                <User className="h-3.5 w-3.5" />
              </span>
            ) : null}
          </div>
        ))}

        {busy ? (
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Searching your meeting memory…
          </div>
        ) : null}
        {error ? (
          <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
            {error}
          </p>
        ) : null}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          void ask(question);
        }}
        className="flex items-center gap-2 border-t border-slate-800/80 p-2"
      >
        <input
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="Ask across meetings…"
          className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-indigo-400"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-500 text-white transition hover:bg-indigo-400 disabled:opacity-40"
          aria-label="Ask"
        >
          {busy ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Send className="h-4 w-4" />
          )}
        </button>
      </form>
    </section>
  );
}
