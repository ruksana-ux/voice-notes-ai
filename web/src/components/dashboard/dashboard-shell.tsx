"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import Link from "next/link";
import { useAuth } from "@clerk/nextjs";
import { AudioLines, Loader2, X } from "lucide-react";
import { apiErrorMessage } from "@/lib/api";
import { useApiClient, useOrgRole } from "@/lib/client";
import { playAudioAt, stopSharedAudio } from "@/lib/playback";
import type {
  Commitment,
  IntelligenceAlert,
  MemoryAnswer,
  NoteDetail,
  NoteSummary,
  ShareLinkOptions,
  ShareLinkResponse,
} from "@/lib/types";
import { CenterPane } from "./center-pane";
import { LeftPane } from "./left-pane";
import { RightPane } from "./right-pane";
import type { DashboardTab } from "./types";
import type { WaveformHandle } from "./waveform-player";

export function DashboardShell() {
  const { orgId } = useAuth();
  // Re-mount on organization switch so all org-scoped state resets cleanly.
  return <DashboardShellInner key={orgId ?? "personal"} />;
}

function DashboardShellInner() {
  const api = useApiClient();
  const { isLoaded, isSignedIn } = useAuth();
  const { orgId, orgRole, isAdmin } = useOrgRole();

  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [commitments, setCommitments] = useState<Commitment[]>([]);
  const [alerts, setAlerts] = useState<IntelligenceAlert[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [note, setNote] = useState<NoteDetail | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [tab, setTab] = useState<DashboardTab>("meetings");
  const [showUpload, setShowUpload] = useState(false);
  const [loadingNotes, setLoadingNotes] = useState(true);
  const [loadingNote, setLoadingNote] = useState(false);
  const [savingSpeakers, setSavingSpeakers] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const waveformRef = useRef<WaveformHandle | null>(null);
  const statusRef = useRef<Record<string, string>>({});

  const notify = useCallback((message: string) => {
    setToast(message);
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const refreshSelected = useCallback(
    async (noteId: string) => {
      setLoadingNote(true);
      try {
        const [detail, status] = await Promise.all([
          api.getNote(noteId),
          api.getNoteStatus(noteId).catch(() => null),
        ]);
        setNote(detail);
        setAudioUrl(status?.audio_url || null);
        if (status?.status) statusRef.current[noteId] = String(status.status);
      } catch (loadError) {
        setNote(null);
        setAudioUrl(null);
        notify(apiErrorMessage(loadError));
      } finally {
        setLoadingNote(false);
      }
    },
    [api, notify],
  );

  const refreshCollections = useCallback(async () => {
    const [commitmentResult, alertResult] = await Promise.allSettled([
      api.listCommitments(),
      api.listAlerts(),
    ]);
    if (commitmentResult.status === "fulfilled") {
      setCommitments(commitmentResult.value);
    }
    if (alertResult.status === "fulfilled") {
      setAlerts(alertResult.value);
    }
  }, [api]);

  // Initial org-scoped load.
  useEffect(() => {
    if (!isLoaded || !isSignedIn) return;
    let cancelled = false;

    Promise.allSettled([api.listNotes(), api.listCommitments(), api.listAlerts()])
      .then(([notesResult, commitmentsResult, alertsResult]) => {
        if (cancelled) return;
        if (notesResult.status === "fulfilled") {
          setNotes(notesResult.value);
          setSelectedId((current) => current ?? notesResult.value[0]?.id ?? null);
        } else {
          notify(apiErrorMessage(notesResult.reason));
        }
        if (commitmentsResult.status === "fulfilled") {
          setCommitments(commitmentsResult.value);
        }
        if (alertsResult.status === "fulfilled") {
          setAlerts(alertsResult.value);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingNotes(false);
      });

    return () => {
      cancelled = true;
    };
  }, [api, isLoaded, isSignedIn, orgId, notify]);

  // Load detail + computed audio URL for the selected note.
  useEffect(() => {
    if (!selectedId) return;
    // Fetch-on-selection is a legitimate external sync; the loading flag is set
    // inside the async loader, not as cascading derived state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refreshSelected(selectedId);
  }, [selectedId, refreshSelected]);

  // Poll the meeting list and react when a note reaches a terminal state.
  useEffect(() => {
    if (!isLoaded || !isSignedIn) return;
    let stopped = false;

    const tick = async () => {
      try {
        const fresh = await api.listNotes();
        if (stopped) return;
        setNotes(fresh);

        const id = selectedId;
        if (!id) return;
        const status = await api.getNoteStatus(id).catch(() => null);
        if (stopped || !status) return;
        setAudioUrl(status.audio_url || null);

        const previous = statusRef.current[id];
        const next = String(status.status || "");
        if (previous && previous !== next && (next === "ready" || next === "failed")) {
          void refreshSelected(id);
          void refreshCollections();
        }
        statusRef.current[id] = next;
      } catch {
        // Transient polling failures are ignored; the next tick retries.
      }
    };

    const interval = window.setInterval(() => void tick(), 4500);
    return () => {
      stopped = true;
      window.clearInterval(interval);
    };
  }, [api, isLoaded, isSignedIn, selectedId, refreshSelected, refreshCollections]);

  // Clear cross-meeting proof audio when the dashboard unmounts.
  useEffect(() => () => stopSharedAudio(), []);

  const handleSelect = (noteId: string) => {
    setSelectedId(noteId);
    setCurrentTime(0);
    setTab("meetings");
    setShowUpload(false);
  };

  const handleNewRecording = () => {
    setTab("meetings");
    setShowUpload(true);
  };

  const handleUploaded = (noteId: string) => {
    statusRef.current[noteId] = "uploading";
    setSelectedId(noteId);
    setCurrentTime(0);
    setTab("meetings");
    setShowUpload(false);
    api
      .listNotes()
      .then((fresh) => setNotes(fresh))
      .catch(() => undefined);
    void refreshSelected(noteId);
  };

  const handleSeek = (seconds: number) => {
    setCurrentTime(seconds);
    waveformRef.current?.seek(seconds);
  };

  const handlePlayTimestamp = useCallback(
    async (noteId: string, seconds: number) => {
      if (selectedId && noteId === selectedId && waveformRef.current) {
        waveformRef.current.playFrom(seconds);
        return;
      }
      try {
        const status = await api.getNoteStatus(noteId);
        if (!status.audio_url) {
          notify("Audio archived per privacy policy — transcript and decisions are still available.");
          return;
        }
        await playAudioAt(status.audio_url, seconds);
      } catch (playError) {
        notify(apiErrorMessage(playError));
      }
    },
    [api, notify, selectedId],
  );

  const handleSaveSpeakers = async (map: Record<string, string>) => {
    if (!selectedId) return;
    setSavingSpeakers(true);
    try {
      const response = await api.updateSpeakers(selectedId, map);
      setNote((current) =>
        current ? { ...current, speaker_map: response.speaker_map } : current,
      );
      notify("Speaker names saved.");
    } catch (saveError) {
      notify(apiErrorMessage(saveError));
    } finally {
      setSavingSpeakers(false);
    }
  };

  const handleToggleCommitment = async (commitment: Commitment) => {
    const next =
      (commitment.status || "pending").toLowerCase() === "fulfilled"
        ? "pending"
        : "fulfilled";
    setBusyId(commitment.id);
    try {
      const response = await api.updateCommitmentStatus(commitment.id, next);
      setCommitments((current) =>
        current.map((item) =>
          item.id === commitment.id
            ? { ...item, status: response.status }
            : item,
        ),
      );
    } catch (toggleError) {
      notify(apiErrorMessage(toggleError));
    } finally {
      setBusyId(null);
    }
  };

  const handleVerifyCommitment = async (commitment: Commitment) => {
    setBusyId(commitment.id);
    try {
      const response = await api.verifyCommitment(
        commitment.id,
        !commitment.verified,
      );
      setCommitments((current) =>
        current.map((item) =>
          item.id === commitment.id
            ? {
                ...item,
                verified: response.verified,
                verified_by: response.verified_by,
              }
            : item,
        ),
      );
      notify(
        response.verified
          ? "Decision verified. It can now appear in client share links."
          : "Verification removed.",
      );
    } catch (verifyError) {
      notify(apiErrorMessage(verifyError));
    } finally {
      setBusyId(null);
    }
  };

  const handleResolveAlert = async (alert: IntelligenceAlert) => {
    try {
      await api.resolveAlert(alert.id);
      setAlerts((current) =>
        current.map((item) =>
          item.id === alert.id ? { ...item, status: "resolved" } : item,
        ),
      );
      notify("Contradiction marked resolved.");
    } catch (resolveError) {
      notify(apiErrorMessage(resolveError));
    }
  };

  const handleAsk = useCallback(
    (question: string): Promise<MemoryAnswer> => api.memoryAsk(question),
    [api],
  );

  const handleCreateShare = useCallback(
    async (options: ShareLinkOptions): Promise<ShareLinkResponse> => {
      if (!selectedId) throw new Error("Select a meeting before sharing.");
      return api.createShareLink(selectedId, options);
    },
    [api, selectedId],
  );

  const handleRevokeShare = useCallback(async () => {
    if (!selectedId) throw new Error("Select a meeting before revoking links.");
    await api.revokeShareLinks(selectedId);
  }, [api, selectedId]);

  const handleDelete = useCallback(async () => {
    if (!selectedId) return;
    await api.deleteNote(selectedId);
    const remaining = notes.filter((item) => item.id !== selectedId);
    setNotes(remaining);
    setCommitments((current) =>
      current.filter((item) => item.note_id !== selectedId),
    );
    setAlerts((current) =>
      current.filter(
        (item) =>
          item.old_note_id !== selectedId && item.new_note_id !== selectedId,
      ),
    );
    setNote(null);
    setAudioUrl(null);
    setCurrentTime(0);
    setSelectedId(remaining[0]?.id ?? null);
    notify("Meeting and audio deleted.");
  }, [api, notes, notify, selectedId]);

  if (!isLoaded) {
    return (
      <div className="flex min-h-screen items-center justify-center gap-3 text-slate-400">
        <Loader2 className="h-5 w-5 animate-spin" />
        Loading workspace…
      </div>
    );
  }

  if (!isSignedIn) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 px-6 text-center">
        <AudioLines className="h-10 w-10 text-indigo-300" />
        <h1 className="text-xl font-semibold text-white">
          Sign in to open the command center
        </h1>
        <p className="max-w-sm text-sm text-slate-400">
          Vocalis uses Clerk B2B organizations to scope every meeting, decision
          and share link.
        </p>
        <Link
          href="/sign-in"
          className="rounded-lg bg-indigo-500 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-400"
        >
          Sign in
        </Link>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col lg:h-screen lg:flex-row lg:overflow-hidden">
      <LeftPane
        notes={notes}
        selectedId={selectedId}
        onSelect={handleSelect}
        activeTab={tab}
        onTabChange={setTab}
        onNewRecording={handleNewRecording}
        orgRole={orgRole}
        isAdmin={isAdmin}
        loading={loadingNotes}
      />

      <CenterPane
        tab={tab}
        note={note}
        audioUrl={audioUrl}
        commitments={commitments}
        alerts={alerts}
        speakerMap={note?.speaker_map ?? {}}
        currentTime={currentTime}
        onTimeUpdate={setCurrentTime}
        waveformRef={waveformRef}
        onSeek={handleSeek}
        onPlayTimestamp={handlePlayTimestamp}
        onSaveSpeakers={handleSaveSpeakers}
        savingSpeakers={savingSpeakers}
        onToggleCommitment={handleToggleCommitment}
        onVerifyCommitment={handleVerifyCommitment}
        onResolveAlert={handleResolveAlert}
        onAsk={handleAsk}
        onPlayCitation={handlePlayTimestamp}
        onUploaded={handleUploaded}
        showUpload={showUpload}
        onToggleUpload={() => setShowUpload((value) => !value)}
        isAdmin={isAdmin}
        onCreateShare={handleCreateShare}
        onRevokeShare={handleRevokeShare}
        onDelete={handleDelete}
        busyId={busyId}
        orgId={orgId}
        loadingNote={loadingNote}
      />

      <RightPane
        note={note}
        commitments={commitments}
        alerts={alerts}
        speakerMap={note?.speaker_map ?? {}}
        onPlay={handlePlayTimestamp}
        onResolveAlert={handleResolveAlert}
        onToggleCommitment={handleToggleCommitment}
        onVerifyCommitment={handleVerifyCommitment}
        onAsk={handleAsk}
        onPlayCitation={handlePlayTimestamp}
        busyId={busyId}
        orgId={orgId}
      />

      {toast ? (
        <div className="fixed bottom-4 left-1/2 z-50 flex w-[min(92vw,420px)] -translate-x-1/2 items-start gap-2 rounded-xl border border-slate-700 bg-slate-900/95 px-3 py-2 text-xs text-slate-200 shadow-2xl backdrop-blur">
          <span className="flex-1">{toast}</span>
          <button
            type="button"
            onClick={() => setToast(null)}
            className="text-slate-500 hover:text-slate-300"
            aria-label="Dismiss notification"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}
    </div>
  );
}
