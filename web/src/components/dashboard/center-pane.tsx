"use client";

import { useEffect, useMemo, useState } from "react";
import type { RefObject } from "react";
import {
  Archive,
  CalendarDays,
  Check,
  Copy,
  Loader2,
  Share2,
  Trash2,
  UploadCloud,
  VolumeX,
  X,
} from "lucide-react";
import { apiErrorMessage } from "@/lib/api";
import type {
  Commitment,
  IntelligenceAlert,
  MemoryAnswer,
  NoteDetail,
  ShareLinkOptions,
  ShareLinkResponse,
} from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";
import { AlertsPanel } from "./alerts-panel";
import { CommitmentsPanel } from "./commitments-panel";
import { OrgSettingsPanel } from "./org-settings-panel";
import { RagChat } from "./rag-chat";
import { StatusBadge } from "./status-badge";
import { TranscriptView } from "./transcript-view";
import type { DashboardTab } from "./types";
import { UploadDropzone } from "./upload-dropzone";
import type { WaveformHandle } from "./waveform-player";
import { WaveformPlayer } from "./waveform-player";

interface CenterPaneProps {
  tab: DashboardTab;
  note: NoteDetail | null;
  audioUrl: string | null;
  commitments: Commitment[];
  alerts: IntelligenceAlert[];
  speakerMap: Record<string, string>;
  currentTime: number;
  onTimeUpdate: (seconds: number) => void;
  waveformRef: RefObject<WaveformHandle | null>;
  onSeek: (seconds: number) => void;
  onPlayTimestamp: (noteId: string, seconds: number) => void;
  onSaveSpeakers: (map: Record<string, string>) => void;
  savingSpeakers: boolean;
  onToggleCommitment: (commitment: Commitment) => void;
  onVerifyCommitment: (commitment: Commitment) => void;
  onResolveAlert: (alert: IntelligenceAlert) => void;
  onAsk: (question: string) => Promise<MemoryAnswer>;
  onPlayCitation: (noteId: string, seconds: number) => void;
  onUploaded: (noteId: string) => void;
  showUpload: boolean;
  onToggleUpload: () => void;
  isAdmin: boolean;
  onCreateShare: (options: ShareLinkOptions) => Promise<ShareLinkResponse>;
  onRevokeShare: () => Promise<void>;
  onDelete: () => Promise<void>;
  busyId: string | null;
  orgId: string | null;
  loadingNote: boolean;
}

export function CenterPane({
  tab,
  note,
  audioUrl,
  commitments,
  alerts,
  speakerMap,
  currentTime,
  onTimeUpdate,
  waveformRef,
  onSeek,
  onPlayTimestamp,
  onSaveSpeakers,
  savingSpeakers,
  onToggleCommitment,
  onVerifyCommitment,
  onResolveAlert,
  onAsk,
  onPlayCitation,
  onUploaded,
  showUpload,
  onToggleUpload,
  isAdmin,
  onCreateShare,
  onRevokeShare,
  onDelete,
  busyId,
  orgId,
  loadingNote,
}: CenterPaneProps) {
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const markers = useMemo(() => {
    if (!note) return [];
    return commitments
      .filter(
        (commitment) =>
          commitment.note_id === note.id &&
          commitment.start_time !== null &&
          commitment.start_time !== undefined,
      )
      .map((commitment) => ({
        id: commitment.id,
        label: commitment.commitment_text,
        time: Number(commitment.start_time),
        verified: Boolean(commitment.verified),
      }));
  }, [commitments, note]);

  const handleDelete = async () => {
    if (!note) return;
    if (!window.confirm(`Delete "${note.title}" and its audio? This cannot be undone.`)) {
      return;
    }
    setDeleting(true);
    setDeleteError(null);
    try {
      await onDelete();
    } catch (error) {
      setDeleteError(apiErrorMessage(error));
    } finally {
      setDeleting(false);
    }
  };

  if (tab === "privacy") {
    return (
      <main className="min-w-0 flex-1 overflow-y-auto p-3 lg:h-full">
        <div className="mx-auto max-w-3xl">
          <OrgSettingsPanel isAdmin={isAdmin} />
        </div>
      </main>
    );
  }

  if (tab === "memory") {
    return (
      <main className="min-w-0 flex-1 overflow-y-auto p-3 lg:h-full">
        <div className="mx-auto flex h-full max-w-4xl flex-col">
          <RagChat
            onAsk={onAsk}
            onPlayCitation={onPlayCitation}
            orgId={orgId}
            className="min-h-[560px] flex-1"
          />
        </div>
      </main>
    );
  }

  if (tab === "commitments") {
    return (
      <main className="min-w-0 flex-1 overflow-y-auto p-3 lg:h-full">
        <div className="mx-auto max-w-4xl space-y-3">
          <PageHeading
            title="All Commitments"
            subtitle="Every decision and action item across the organization, with human verification and audio proof."
          />
          <CommitmentsPanel
            commitments={commitments}
            speakerMap={speakerMap}
            onPlayTimestamp={onPlayTimestamp}
            onToggleStatus={onToggleCommitment}
            onVerify={onVerifyCommitment}
            busyId={busyId}
            emptyText="No commitments yet. Upload a meeting to extract decisions."
          />
        </div>
      </main>
    );
  }

  if (tab === "alerts") {
    return (
      <main className="min-w-0 flex-1 overflow-y-auto p-3 lg:h-full">
        <div className="mx-auto max-w-4xl space-y-3">
          <PageHeading
            title="Contradiction & Blocker Alerts"
            subtitle="Cross-meeting conflicts, reversed decisions and recurring blockers with audio on both sides."
          />
          <AlertsPanel
            alerts={alerts}
            speakerMap={speakerMap}
            onPlay={onPlayTimestamp}
            onResolve={onResolveAlert}
            emptyText="No cross-meeting contradictions detected yet."
          />
        </div>
      </main>
    );
  }

  const hasAudio = Boolean(audioUrl && audioUrl.trim());
  const activeStatus = (note?.status || "").toLowerCase();
  const isProcessingAudio =
    activeStatus === "uploading" || activeStatus === "processing";
  const archived =
    Boolean(note) && !hasAudio && !note?.audio_public_id && !isProcessingAudio;

  return (
    <main className="min-w-0 flex-1 space-y-3 overflow-y-auto p-3 lg:h-full">
      {showUpload ? (
        <UploadDropzone
          onUploaded={(noteId) => {
            onUploaded(noteId);
            onToggleUpload();
          }}
          onClose={onToggleUpload}
        />
      ) : null}

      {loadingNote && !note ? (
        <div className="space-y-3">
          <div className="h-24 animate-pulse rounded-2xl bg-slate-800/40" />
          <div className="h-40 animate-pulse rounded-2xl bg-slate-800/40" />
          <div className="h-64 animate-pulse rounded-2xl bg-slate-800/40" />
        </div>
      ) : !note ? (
        <div className="flex h-full min-h-[420px] flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center">
          <UploadCloud className="h-10 w-10 text-slate-600" />
          <h2 className="text-base font-semibold text-slate-200">
            Select a meeting or start a new recording
          </h2>
          <p className="max-w-md text-sm text-slate-500">
            Drop an audio file, record with your browser mic, and Vocalis will
            diarize the transcript, extract decisions and flag contradictions.
          </p>
          {!showUpload ? (
            <button
              type="button"
              onClick={onToggleUpload}
              className="rounded-lg bg-indigo-500 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-400"
            >
              New Recording / Upload
            </button>
          ) : null}
        </div>
      ) : (
        <>
          <header className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="truncate text-lg font-semibold text-white">
                    {note.title || "Untitled Recording"}
                  </h1>
                  <StatusBadge status={note.status} />
                  {archived ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-200">
                      <Archive className="h-3 w-3" />
                      Audio archived per privacy policy
                    </span>
                  ) : null}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                  <span className="inline-flex items-center gap-1">
                    <CalendarDays className="h-3 w-3" />
                    {formatDate(note.created_at)}
                  </span>
                  <span>{note.utterances?.length ?? 0} utterances</span>
                  {note.summary ? (
                    <span className="line-clamp-1 max-w-xl text-slate-400">
                      {note.summary}
                    </span>
                  ) : null}
                </div>
              </div>

              {isAdmin ? (
                <div className="flex items-center gap-2">
                  <ShareControls
                    key={note.id}
                    onCreate={onCreateShare}
                    onRevoke={onRevokeShare}
                  />
                  <button
                    type="button"
                    onClick={() => void handleDelete()}
                    disabled={deleting}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20 disabled:opacity-40"
                  >
                    {deleting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="h-3.5 w-3.5" />
                    )}
                    Delete
                  </button>
                </div>
              ) : null}
            </div>
            {deleteError ? (
              <p className="mt-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-300">
                {deleteError}
              </p>
            ) : null}
          </header>

          {note.status === "failed" && note.error_message ? (
            <p className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              Processing failed: {note.error_message}
            </p>
          ) : null}

          {hasAudio ? (
            <WaveformPlayer
              key={audioUrl ?? note.id}
              ref={waveformRef}
              audioUrl={audioUrl as string}
              markers={markers}
              onTimeUpdate={onTimeUpdate}
            />
          ) : archived ? (
            <div className="flex items-center gap-2 rounded-2xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
              <Archive className="h-4 w-4" />
              Audio archived per privacy policy — the transcript and verified
              decisions remain available.
            </div>
          ) : activeStatus === "uploading" || activeStatus === "processing" ? (
            <div className="flex items-center gap-2 rounded-2xl border border-slate-800/80 bg-slate-900/40 px-4 py-3 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              Audio is being processed — the waveform will appear when the note is
              ready.
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-2xl border border-slate-800/80 bg-slate-900/40 px-4 py-3">
              <VolumeX className="h-4 w-4 text-slate-500" />
              <span className="rounded-full border border-slate-700 bg-slate-800/60 px-2 py-0.5 text-xs text-slate-300">
                No audio file attached to this note
              </span>
            </div>
          )}

          <TranscriptView
            utterances={note.utterances ?? []}
            transcript={note.transcript}
            speakerMap={speakerMap}
            currentTime={currentTime}
            onSeek={onSeek}
            onSaveSpeakers={onSaveSpeakers}
            savingSpeakers={savingSpeakers}
          />
        </>
      )}
    </main>
  );
}

function PageHeading({
  title,
  subtitle,
}: {
  title: string;
  subtitle: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-4">
      <h1 className="text-base font-semibold text-white">{title}</h1>
      <p className="mt-1 text-sm text-slate-400">{subtitle}</p>
    </div>
  );
}

function ShareControls({
  onCreate,
  onRevoke,
}: {
  onCreate: (options: ShareLinkOptions) => Promise<ShareLinkResponse>;
  onRevoke: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [hideTranscript, setHideTranscript] = useState(true);
  const [days, setDays] = useState(7);
  const [busy, setBusy] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [result, setResult] = useState<ShareLinkResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  const portalUrl = result
    ? `${typeof window !== "undefined" ? window.location.origin : ""}/share/${result.token}`
    : "";

  const create = async () => {
    setBusy(true);
    setError(null);
    setCopied(false);
    try {
      const created = await onCreate({
        hide_transcript: hideTranscript,
        expires_in_days: days > 0 ? days : null,
      });
      setResult(created);
    } catch (createError) {
      setError(apiErrorMessage(createError));
    } finally {
      setBusy(false);
    }
  };

  const revoke = async () => {
    setRevoking(true);
    setError(null);
    try {
      await onRevoke();
      setResult(null);
    } catch (revokeError) {
      setError(apiErrorMessage(revokeError));
    } finally {
      setRevoking(false);
    }
  };

  const copy = async () => {
    if (!portalUrl) return;
    try {
      await navigator.clipboard.writeText(portalUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Could not access the clipboard. Copy the link manually.");
    }
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition",
          open
            ? "border-indigo-400/60 bg-indigo-500/15 text-indigo-200"
            : "border-slate-700 text-slate-300 hover:border-slate-500 hover:text-white",
        )}
      >
        <Share2 className="h-3.5 w-3.5" />
        Share
      </button>

      {open ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="Share with client"
          onClick={() => setOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-100">
                  Share with Client
                </h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  B2B2C client portal
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-slate-500 transition hover:text-slate-300"
                aria-label="Close share dialog"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

          <label className="mt-2 flex items-start gap-2 rounded-lg border border-slate-800 bg-slate-950/50 p-2">
            <input
              type="checkbox"
              checked={hideTranscript}
              onChange={(event) => setHideTranscript(event.target.checked)}
              className="mt-0.5 h-3.5 w-3.5 accent-indigo-500"
            />
            <span>
              <span className="block text-[11px] font-medium text-slate-200">
                Hide full transcript &amp; recording
              </span>
              <span className="block text-[10px] text-slate-500">
                Clients only hear trimmed clips for verified decisions.
              </span>
            </span>
          </label>

          <label className="mt-2 flex items-center justify-between gap-2 text-[11px] text-slate-400">
            Expires in
            <span className="flex items-center gap-1">
              <input
                type="number"
                min={0}
                max={365}
                value={days}
                onChange={(event) => setDays(Number(event.target.value) || 0)}
                className="w-16 rounded-md border border-slate-700 bg-slate-950/60 px-2 py-1 text-right text-slate-200 outline-none focus:border-indigo-400"
              />
              days
            </span>
          </label>

          <button
            type="button"
            onClick={() => void create()}
            disabled={busy}
            className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-500 px-3 py-2 text-xs font-medium text-white transition hover:bg-indigo-400 disabled:opacity-40"
          >
            {busy ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Share2 className="h-3.5 w-3.5" />
            )}
            Create share link
          </button>

          {result ? (
            <div className="mt-2 space-y-1.5">
              <div className="flex items-center gap-1">
                <input
                  readOnly
                  value={portalUrl}
                  className="min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-950/60 px-2 py-1 text-[10px] text-slate-300"
                />
                <button
                  type="button"
                  onClick={() => void copy()}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-700 text-slate-300 hover:border-slate-500 hover:text-white"
                  aria-label="Copy share link"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                </button>
              </div>
              <button
                type="button"
                onClick={() => void revoke()}
                disabled={revoking}
                className="text-[10px] text-rose-400 hover:text-rose-300 disabled:opacity-40"
              >
                {revoking ? "Revoking…" : "Revoke all share links"}
              </button>
            </div>
          ) : null}

          {error ? (
            <p className="mt-2 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[10px] text-rose-300">
              {error}
            </p>
          ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
