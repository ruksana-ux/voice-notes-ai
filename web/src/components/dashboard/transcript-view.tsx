"use client";

import { useMemo, useState } from "react";
import { Check, Mic2, PencilLine } from "lucide-react";
import type { Utterance } from "@/lib/types";
import {
  cn,
  resolveSpeaker,
  utteranceEnd,
  utteranceSpeaker,
  utteranceStart,
  utteranceText,
} from "@/lib/utils";
import { TimestampButton } from "./timestamp-button";

interface TranscriptViewProps {
  utterances: Utterance[];
  transcript?: string;
  speakerMap: Record<string, string>;
  currentTime: number;
  onSeek: (seconds: number) => void;
  onSaveSpeakers: (map: Record<string, string>) => Promise<void> | void;
  savingSpeakers?: boolean;
}

export function TranscriptView({
  utterances,
  transcript,
  speakerMap,
  currentTime,
  onSeek,
  onSaveSpeakers,
  savingSpeakers = false,
}: TranscriptViewProps) {
  const speakerIds = useMemo(() => {
    const ids = new Set<string>();
    for (const utterance of utterances) ids.add(utteranceSpeaker(utterance));
    for (const key of Object.keys(speakerMap)) ids.add(key);
    return Array.from(ids).sort();
  }, [utterances, speakerMap]);

  const [draft, setDraft] = useState<Record<string, string>>(speakerMap);
  const [syncedMap, setSyncedMap] = useState(speakerMap);

  // Re-sync local edits when the server-provided speaker map changes. This is
  // the documented "derive state from props" pattern and avoids an effect.
  if (syncedMap !== speakerMap) {
    setSyncedMap(speakerMap);
    setDraft(speakerMap);
  }

  const activeIndex = useMemo(() => {
    return utterances.findIndex(
      (utterance) =>
        currentTime >= utteranceStart(utterance) &&
        currentTime < utteranceEnd(utterance),
    );
  }, [utterances, currentTime]);

  const dirty = useMemo(
    () =>
      speakerIds.some(
        (id) => (draft[id] ?? "").trim() !== (speakerMap[id] ?? "").trim(),
      ),
    [draft, speakerIds, speakerMap],
  );

  const save = () => {
    const cleaned: Record<string, string> = {};
    for (const id of speakerIds) {
      const value = (draft[id] ?? "").trim();
      if (value) cleaned[id] = value;
    }
    void onSaveSpeakers(cleaned);
  };

  return (
    <section className="rounded-2xl border border-slate-800/80 bg-slate-900/40">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <Mic2 className="h-4 w-4 text-indigo-300" />
          <h2 className="text-sm font-semibold text-slate-100">Transcript</h2>
          <span className="text-[11px] text-slate-500">
            {utterances.length} utterances
          </span>
        </div>
        <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
          <PencilLine className="h-3.5 w-3.5" />
          Click a timestamp to seek
        </span>
      </header>

      {speakerIds.length > 0 ? (
        <div className="border-b border-slate-800/80 bg-slate-950/30 px-4 py-3">
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Resolve speakers
          </div>
          <div className="flex flex-wrap items-end gap-2">
            {speakerIds.map((id) => (
              <label key={id} className="flex flex-col gap-1">
                <span className="font-mono text-[10px] text-slate-500">{id}</span>
                <input
                  value={draft[id] ?? ""}
                  onChange={(event) =>
                    setDraft((prev) => ({ ...prev, [id]: event.target.value }))
                  }
                  placeholder={id}
                  className="w-32 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-indigo-400"
                />
              </label>
            ))}
            <button
              type="button"
              onClick={save}
              disabled={!dirty || savingSpeakers}
              className="inline-flex items-center gap-1 rounded-md bg-indigo-500 px-2.5 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-400 disabled:opacity-40"
            >
              <Check className="h-3.5 w-3.5" />
              {savingSpeakers ? "Saving…" : "Save names"}
            </button>
          </div>
        </div>
      ) : null}

      <div className="max-h-[420px] overflow-y-auto p-2">
        {utterances.length === 0 ? (
          <div className="p-4 text-sm leading-relaxed text-slate-400 whitespace-pre-wrap">
            {transcript?.trim() || "No transcript available yet."}
          </div>
        ) : (
          <ul className="space-y-1">
            {utterances.map((utterance, index) => {
              const start = utteranceStart(utterance);
              const speakerId = utteranceSpeaker(utterance);
              const speakerName = resolveSpeaker(speakerMap, speakerId);
              const active = index === activeIndex;
              return (
                <li
                  key={`${start}-${index}`}
                  className={cn(
                    "group flex gap-3 rounded-xl px-2 py-2 transition",
                    active
                      ? "bg-indigo-500/10 ring-1 ring-inset ring-indigo-500/30"
                      : "hover:bg-slate-800/50",
                  )}
                >
                  <div className="pt-0.5">
                    <TimestampButton
                      seconds={start}
                      speaker={speakerName}
                      active={active}
                      onClick={() => onSeek(start)}
                    />
                  </div>
                  <p
                    className={cn(
                      "flex-1 text-sm leading-relaxed",
                      active ? "text-slate-100" : "text-slate-300",
                    )}
                  >
                    {utteranceText(utterance)}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
