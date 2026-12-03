"use client";

import { GitCompareArrows, Sparkles } from "lucide-react";
import type {
  Commitment,
  IntelligenceAlert,
  MemoryAnswer,
  NoteDetail,
} from "@/lib/types";
import { AlertsPanel } from "./alerts-panel";
import { CommitmentsPanel } from "./commitments-panel";
import { RagChat } from "./rag-chat";

interface RightPaneProps {
  note: NoteDetail | null;
  commitments: Commitment[];
  alerts: IntelligenceAlert[];
  speakerMap: Record<string, string>;
  onPlay: (noteId: string, seconds: number) => void;
  onResolveAlert: (alert: IntelligenceAlert) => void;
  onToggleCommitment: (commitment: Commitment) => void;
  onVerifyCommitment: (commitment: Commitment) => void;
  onAsk: (question: string) => Promise<MemoryAnswer>;
  onPlayCitation: (noteId: string, seconds: number) => void;
  busyId: string | null;
  orgId: string | null;
}

export function RightPane({
  note,
  commitments,
  alerts,
  speakerMap,
  onPlay,
  onResolveAlert,
  onToggleCommitment,
  onVerifyCommitment,
  onAsk,
  onPlayCitation,
  busyId,
  orgId,
}: RightPaneProps) {
  const noteId = note?.id ?? null;

  const noteAlerts = noteId
    ? alerts.filter(
        (alert) =>
          alert.old_note_id === noteId || alert.new_note_id === noteId,
      )
    : [];

  const noteCommitments = noteId
    ? commitments.filter((commitment) => commitment.note_id === noteId)
    : [];

  return (
    <aside className="flex w-full shrink-0 flex-col gap-3 border-t border-slate-800/80 bg-slate-950/40 p-3 lg:h-full lg:w-[360px] lg:overflow-y-auto lg:border-l lg:border-t-0">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <GitCompareArrows className="h-4 w-4 text-amber-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            Live Intelligence
          </h2>
        </div>
        <span className="max-w-[55%] truncate text-[10px] text-slate-500">
          {note ? note.title : "No meeting selected"}
        </span>
      </div>

      <AlertsPanel
        alerts={noteAlerts}
        speakerMap={speakerMap}
        onPlay={onPlay}
        onResolve={onResolveAlert}
        title="Contradictions & Blockers"
        emptyText="No contradictions detected for this meeting."
      />

      <CommitmentsPanel
        commitments={noteCommitments}
        speakerMap={speakerMap}
        onPlayTimestamp={onPlay}
        onToggleStatus={onToggleCommitment}
        onVerify={onVerifyCommitment}
        busyId={busyId}
        title="Decisions & Action Items"
        emptyText="Select a meeting to see its decisions."
      />

      <div className="flex items-center gap-2 pt-1">
        <Sparkles className="h-4 w-4 text-indigo-300" />
        <h2 className="text-sm font-semibold text-slate-100">Ask your memory</h2>
      </div>
      <RagChat
        onAsk={onAsk}
        onPlayCitation={onPlayCitation}
        compact
        orgId={orgId}
      />
    </aside>
  );
}
