"use client";

import {
  BadgeCheck,
  CalendarDays,
  Circle,
  CheckCircle2,
  ListChecks,
  User,
} from "lucide-react";
import type { Commitment } from "@/lib/types";
import { cn, resolveSpeaker } from "@/lib/utils";
import { TimestampButton } from "./timestamp-button";

interface CommitmentsPanelProps {
  commitments: Commitment[];
  speakerMap: Record<string, string>;
  onPlayTimestamp: (noteId: string, seconds: number) => void;
  onToggleStatus: (commitment: Commitment) => void;
  onVerify: (commitment: Commitment) => void;
  busyId?: string | null;
  title?: string;
  emptyText?: string;
  className?: string;
}

export function CommitmentsPanel({
  commitments,
  speakerMap,
  onPlayTimestamp,
  onToggleStatus,
  onVerify,
  busyId,
  title = "Action Items & Decisions",
  emptyText = "No commitments captured for this meeting yet.",
  className,
}: CommitmentsPanelProps) {
  return (
    <section
      className={cn(
        "rounded-2xl border border-slate-800/80 bg-slate-900/40",
        className,
      )}
    >
      <header className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <ListChecks className="h-4 w-4 text-indigo-300" />
          <h2 className="text-sm font-semibold text-slate-100">{title}</h2>
        </div>
        <span className="text-[11px] text-slate-500">
          {commitments.length} item{commitments.length === 1 ? "" : "s"}
        </span>
      </header>

      {commitments.length === 0 ? (
        <p className="p-4 text-sm text-slate-500">{emptyText}</p>
      ) : (
        <ul className="divide-y divide-slate-800/70">
          {commitments.map((commitment) => {
            const done =
              (commitment.status || "pending").toLowerCase() === "fulfilled";
            const speakerName = resolveSpeaker(
              speakerMap,
              commitment.speaker_id || commitment.speaker,
            );
            const busy = busyId === commitment.id;
            return (
              <li key={commitment.id} className="px-4 py-3">
                <div className="flex items-start gap-3">
                  <button
                    type="button"
                    role="checkbox"
                    aria-checked={done}
                    aria-label={
                      done ? "Mark commitment pending" : "Mark commitment fulfilled"
                    }
                    onClick={() => onToggleStatus(commitment)}
                    disabled={busy}
                    className={cn(
                      "mt-0.5 shrink-0 rounded-full transition disabled:opacity-40",
                      done
                        ? "text-emerald-400 hover:text-emerald-300"
                        : "text-slate-500 hover:text-indigo-300",
                    )}
                  >
                    {done ? (
                      <CheckCircle2 className="h-5 w-5" />
                    ) : (
                      <Circle className="h-5 w-5" />
                    )}
                  </button>

                  <div className="min-w-0 flex-1">
                    <p
                      className={cn(
                        "text-sm leading-snug",
                        done
                          ? "text-slate-500 line-through"
                          : "text-slate-200",
                      )}
                    >
                      {commitment.commitment_text}
                    </p>

                    <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                      <span className="inline-flex items-center gap-1">
                        <User className="h-3 w-3" />
                        {speakerName}
                      </span>
                      {commitment.owner ? (
                        <span className="rounded bg-slate-800/70 px-1.5 py-0.5">
                          owner: {commitment.owner}
                        </span>
                      ) : null}
                      {commitment.deadline ? (
                        <span className="inline-flex items-center gap-1">
                          <CalendarDays className="h-3 w-3" />
                          {commitment.deadline}
                        </span>
                      ) : null}
                      <span className="rounded bg-slate-800/70 px-1.5 py-0.5 uppercase tracking-wide">
                        {commitment.item_type || "commitment"}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {commitment.start_time !== null &&
                      commitment.start_time !== undefined ? (
                        <TimestampButton
                          seconds={Number(commitment.start_time)}
                          speaker={speakerName}
                          onClick={() =>
                            onPlayTimestamp(
                              commitment.note_id,
                              Number(commitment.start_time),
                            )
                          }
                        />
                      ) : null}

                      <button
                        type="button"
                        onClick={() => onVerify(commitment)}
                        disabled={busy}
                        className={cn(
                          "inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition disabled:opacity-40",
                          commitment.verified
                            ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
                            : "border-slate-700 text-slate-300 hover:border-emerald-400/60 hover:text-emerald-300",
                        )}
                        title={
                          commitment.verified
                            ? "Remove human verification"
                            : "Mark as human-verified"
                        }
                      >
                        <BadgeCheck className="h-3.5 w-3.5" />
                        {commitment.verified ? "Verified ✓" : "Verify ✓"}
                      </button>

                      {commitment.verified && commitment.verified_by ? (
                        <span className="text-[10px] text-slate-500">
                          by {commitment.verified_by}
                        </span>
                      ) : null}
                    </div>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
