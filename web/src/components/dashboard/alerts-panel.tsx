"use client";

import {
  AlertTriangle,
  ArrowRight,
  Check,
  GitCompareArrows,
  OctagonAlert,
  Play,
} from "lucide-react";
import type { IntelligenceAlert } from "@/lib/types";
import {
  cn,
  formatClock,
  resolveSpeaker,
  severityClasses,
} from "@/lib/utils";

interface AlertsPanelProps {
  alerts: IntelligenceAlert[];
  speakerMap: Record<string, string>;
  onPlay: (noteId: string, seconds: number) => void;
  onResolve?: (alert: IntelligenceAlert) => void;
  title?: string;
  emptyText?: string;
  className?: string;
}

function alertTypeLabel(type?: string): string {
  switch ((type || "").toLowerCase()) {
    case "decision_reversal":
      return "Decision reversal";
    case "blocker":
      return "Recurring blocker";
    case "contradiction":
      return "Contradiction";
    default:
      return type ? type.replace(/_/g, " ") : "Cross-meeting alert";
  }
}

export function AlertsPanel({
  alerts,
  speakerMap,
  onPlay,
  onResolve,
  title = "Contradiction & Blocker Intelligence",
  emptyText = "No active contradictions or blockers detected.",
  className,
}: AlertsPanelProps) {
  return (
    <section
      className={cn(
        "rounded-2xl border border-slate-800/80 bg-slate-900/40",
        className,
      )}
    >
      <header className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <GitCompareArrows className="h-4 w-4 text-amber-300" />
          <h2 className="text-sm font-semibold text-slate-100">{title}</h2>
        </div>
        <span className="text-[11px] text-slate-500">{alerts.length} active</span>
      </header>

      {alerts.length === 0 ? (
        <p className="p-4 text-sm text-slate-500">{emptyText}</p>
      ) : (
        <ul className="space-y-3 p-3">
          {alerts.map((alert) => {
            const severity = severityClasses(alert.severity);
            const oldSpeaker = resolveSpeaker(
              speakerMap,
              alert.old_speaker_name || alert.old_speaker,
            );
            const newSpeaker = resolveSpeaker(
              speakerMap,
              alert.new_speaker_name || alert.new_speaker,
            );
            const resolved =
              (alert.status || "").toLowerCase() === "resolved";
            return (
              <li
                key={alert.id}
                className={cn(
                  "rounded-xl border border-slate-800 bg-slate-950/50 p-3",
                  resolved && "opacity-60",
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide",
                      severity,
                    )}
                  >
                    {alert.alert_type === "blocker" ? (
                      <OctagonAlert className="h-3 w-3" />
                    ) : (
                      <AlertTriangle className="h-3 w-3" />
                    )}
                    {alertTypeLabel(alert.alert_type)}
                  </span>
                  <span className="text-[10px] uppercase tracking-wide text-slate-500">
                    {alert.severity || "medium"}
                  </span>
                  {resolved ? (
                    <span className="ml-auto inline-flex items-center gap-1 text-[10px] text-emerald-400">
                      <Check className="h-3 w-3" /> resolved
                    </span>
                  ) : null}
                </div>

                <h3 className="mt-2 text-sm font-semibold text-slate-100">
                  {alert.title || "Conflicting decision detected"}
                </h3>
                {alert.explanation ? (
                  <p className="mt-1 text-xs leading-relaxed text-slate-400">
                    {alert.explanation}
                  </p>
                ) : null}

                <div className="mt-3 grid gap-2 sm:grid-cols-[1fr_auto_1fr]">
                  <Side
                    heading="Earlier"
                    noteTitle={alert.old_note_title}
                    speaker={oldSpeaker}
                    startTime={alert.old_start_time}
                    noteId={alert.old_note_id}
                    onPlay={onPlay}
                  />
                  <div className="hidden items-center justify-center sm:flex">
                    <ArrowRight className="h-4 w-4 text-slate-600" />
                  </div>
                  <Side
                    heading="Latest"
                    noteTitle={alert.new_note_title}
                    speaker={newSpeaker}
                    startTime={alert.new_start_time}
                    noteId={alert.new_note_id}
                    onPlay={onPlay}
                  />
                </div>

                {!resolved && onResolve ? (
                  <button
                    type="button"
                    onClick={() => onResolve(alert)}
                    className="mt-3 inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-300 transition hover:border-emerald-400/60 hover:text-emerald-300"
                  >
                    <Check className="h-3.5 w-3.5" />
                    Mark resolved
                  </button>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Side({
  heading,
  noteTitle,
  speaker,
  startTime,
  noteId,
  onPlay,
}: {
  heading: string;
  noteTitle?: string;
  speaker: string;
  startTime?: number;
  noteId?: string;
  onPlay: (noteId: string, seconds: number) => void;
}) {
  const time = Number(startTime ?? 0);
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-2.5">
      <div className="text-[10px] font-medium uppercase tracking-wide text-slate-500">
        {heading}
      </div>
      <div className="mt-1 truncate text-xs font-medium text-slate-200">
        {noteTitle || "Unknown meeting"}
      </div>
      <div className="mt-0.5 text-[11px] text-slate-400">{speaker}</div>
      {noteId ? (
        <button
          type="button"
          onClick={() => onPlay(noteId, time)}
          className="mt-2 inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 font-mono text-[10px] text-slate-300 transition hover:border-indigo-400/60 hover:text-white"
        >
          <Play className="h-3 w-3 fill-current" />
          {formatClock(time)}
        </button>
      ) : null}
    </div>
  );
}
