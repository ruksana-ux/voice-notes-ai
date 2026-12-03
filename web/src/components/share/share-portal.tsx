"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  AudioLines,
  BadgeCheck,
  CalendarDays,
  Lock,
  Loader2,
  Play,
  ShieldCheck,
} from "lucide-react";
import { ApiError, apiErrorMessage, fetchPublicShare } from "@/lib/api";
import { playAudioAt } from "@/lib/playback";
import type {
  IntelligenceAlert,
  PublicShare,
  PublicShareDecision,
} from "@/lib/types";
import { formatClock, formatDate } from "@/lib/utils";
import { WaveformPlayer } from "@/components/dashboard/waveform-player";

export function SharePortal({ token }: { token: string }) {
  const [share, setShare] = useState<PublicShare | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [httpStatus, setHttpStatus] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [playError, setPlayError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchPublicShare(token)
      .then((data) => {
        if (cancelled) return;
        setShare(data);
        setError(null);
        setHttpStatus(null);
      })
      .catch((loadError: unknown) => {
        if (cancelled) return;
        setError(apiErrorMessage(loadError));
        setHttpStatus(loadError instanceof ApiError ? loadError.status : null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const markers = useMemo(() => {
    if (!share) return [];
    return share.decisions
      .filter(
        (decision) =>
          decision.start_time !== null && decision.start_time !== undefined,
      )
      .map((decision) => ({
        id: decision.id,
        label: decision.commitment_text,
        time: Number(decision.start_time),
        verified: true,
      }));
  }, [share]);

  const playDecision = async (decision: PublicShareDecision) => {
    if (!share) return;
    setPlayError(null);
    try {
      if (share.hide_transcript) {
        const clip = share.audio.clips?.find(
          (candidate) => candidate.commitment_id === decision.id,
        );
        if (!clip) {
          setPlayError("No trimmed audio clip is available for this decision.");
          return;
        }
        await playAudioAt(clip.url, 0);
      } else if (share.audio.audio_url) {
        await playAudioAt(
          share.audio.audio_url,
          Number(decision.start_time ?? 0),
        );
      } else {
        setPlayError("Audio archived per privacy policy.");
      }
    } catch (playbackError) {
      setPlayError(apiErrorMessage(playbackError));
    }
  };

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center gap-3 text-slate-400">
        <Loader2 className="h-5 w-5 animate-spin" />
        Loading shared brief…
      </main>
    );
  }

  if (error || !share) {
    const expired = httpStatus === 410;
    const missing = httpStatus === 404;
    return (
      <main className="flex min-h-screen items-center justify-center px-6">
        <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/60 p-6 text-center">
          <Lock className="mx-auto h-9 w-9 text-slate-500" />
          <h1 className="mt-3 text-lg font-semibold text-white">
            {expired
              ? "This share link has expired or was revoked"
              : missing
                ? "Share link not found"
                : "Unable to open this share link"}
          </h1>
          <p className="mt-2 text-sm text-slate-400">
            {expired
              ? "Ask the organization that shared this brief to issue a new link."
              : missing
                ? "The token is invalid. Check that the full link was copied."
                : error}
          </p>
        </div>
      </main>
    );
  }

  const hidden = share.hide_transcript;

  return (
    <main className="mx-auto w-full max-w-4xl px-5 py-10">
      <header className="rounded-2xl border border-slate-800/80 bg-slate-900/50 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500/20 ring-1 ring-indigo-400/40">
              <AudioLines className="h-5 w-5 text-indigo-300" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-100">Vocalis</div>
              <div className="text-[10px] uppercase tracking-wide text-slate-500">
                Verified client brief
              </div>
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300">
            <ShieldCheck className="h-3.5 w-3.5" />
            Read-only · verified decisions only
          </span>
        </div>

        <h1 className="mt-4 text-2xl font-semibold tracking-tight text-white">
          {share.title}
        </h1>
        <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
          <span className="inline-flex items-center gap-1">
            <CalendarDays className="h-3 w-3" />
            {formatDate(share.created_at)}
          </span>
          <span>{share.decisions.length} verified decisions</span>
          {hidden ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-amber-200">
              <Lock className="h-3 w-3" />
              Transcript withheld
            </span>
          ) : null}
        </div>
      </header>

      {!hidden && share.audio.audio_url ? (
        <div className="mt-4">
          <WaveformPlayer audioUrl={share.audio.audio_url} markers={markers} />
        </div>
      ) : null}

      {hidden ? (
        <p className="mt-4 rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-3 text-xs text-slate-400">
          The full recording and transcript are withheld. Each verified decision
          below includes only its trimmed audio proof.
        </p>
      ) : null}

      {playError ? (
        <p className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {playError}
        </p>
      ) : null}

      <section className="mt-6">
        <div className="mb-2 flex items-center gap-2">
          <BadgeCheck className="h-4 w-4 text-emerald-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            Verified decisions
          </h2>
        </div>
        {share.decisions.length === 0 ? (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/40 p-5 text-sm text-slate-500">
            No decisions have been verified for this meeting yet.
          </div>
        ) : (
          <ul className="space-y-3">
            {share.decisions.map((decision) => {
              const clip = share.audio.clips?.find(
                (candidate) => candidate.commitment_id === decision.id,
              );
              return (
                <li
                  key={decision.id}
                  className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-4"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                      <BadgeCheck className="h-3 w-3" />
                      Verified
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {decision.speaker_name ||
                        decision.speaker ||
                        "Unknown speaker"}
                    </span>
                    {decision.deadline ? (
                      <span className="text-[11px] text-slate-500">
                        · due {decision.deadline}
                      </span>
                    ) : null}
                    {decision.start_time !== null &&
                    decision.start_time !== undefined ? (
                      <button
                        type="button"
                        onClick={() => void playDecision(decision)}
                        className="ml-auto inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 font-mono text-[11px] text-slate-300 transition hover:border-indigo-400/60 hover:text-white"
                      >
                        <Play className="h-3 w-3 fill-current" />
                        {formatClock(Number(decision.start_time))}
                      </button>
                    ) : null}
                  </div>

                  <p className="mt-2 text-sm leading-relaxed text-slate-200">
                    {decision.commitment_text}
                  </p>

                  {hidden && clip ? (
                    <audio
                      controls
                      preload="none"
                      src={clip.url}
                      className="mt-3 w-full"
                    >
                      Your browser does not support embedded audio.
                    </audio>
                  ) : null}

                  {decision.verified_by ? (
                    <p className="mt-2 text-[10px] text-slate-500">
                      Verified by {decision.verified_by}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {share.alerts.length > 0 ? (
        <section className="mt-8">
          <div className="mb-2 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-300" />
            <h2 className="text-sm font-semibold text-slate-100">
              Contradictions &amp; changes
            </h2>
          </div>
          <ul className="space-y-3">
            {share.alerts.map((alert) => (
              <PublicAlertCard
                key={alert.id}
                alert={alert}
                share={share}
                onPlay={playDecision}
              />
            ))}
          </ul>
        </section>
      ) : null}

      {!hidden && share.transcript ? (
        <details className="mt-8 rounded-2xl border border-slate-800/80 bg-slate-900/40 p-4">
          <summary className="cursor-pointer text-sm font-semibold text-slate-200">
            Full transcript
          </summary>
          <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-slate-400">
            {share.transcript}
          </p>
        </details>
      ) : null}

      <footer className="mt-10 border-t border-slate-800/70 pt-4 text-center text-[11px] text-slate-600">
        Shared securely with Vocalis · audio proof is timestamp-linked to the
        original meeting
      </footer>
    </main>
  );
}

function PublicAlertCard({
  alert,
  share,
  onPlay,
}: {
  alert: IntelligenceAlert;
  share: PublicShare;
  onPlay: (decision: PublicShareDecision) => void;
}) {
  const oldSpeaker =
    alert.old_speaker_name || alert.old_speaker || "Unknown speaker";
  const newSpeaker =
    alert.new_speaker_name || alert.new_speaker || "Unknown speaker";

  const canPlay = (noteId?: string, startTime?: number) => {
    if (share.hide_transcript) return false;
    if (!share.audio.audio_url) return false;
    if (!noteId || noteId !== share.note_id) return false;
    return startTime !== undefined && startTime !== null;
  };

  return (
    <li className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-amber-300">
          <AlertTriangle className="h-3 w-3" />
          {(alert.alert_type || "contradiction").replace(/_/g, " ")}
        </span>
        <span className="text-[10px] uppercase tracking-wide text-slate-500">
          {alert.severity || "medium"}
        </span>
      </div>
      <h3 className="mt-2 text-sm font-semibold text-slate-100">
        {alert.title || "Conflicting decision"}
      </h3>
      {alert.explanation ? (
        <p className="mt-1 text-xs leading-relaxed text-slate-400">
          {alert.explanation}
        </p>
      ) : null}

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3">
          <div className="text-[10px] uppercase tracking-wide text-slate-500">
            Earlier
          </div>
          <div className="mt-1 truncate text-xs font-medium text-slate-200">
            {alert.old_note_title || "Unknown meeting"}
          </div>
          <div className="text-[11px] text-slate-400">{oldSpeaker}</div>
          {canPlay(alert.old_note_id, alert.old_start_time) ? (
            <button
              type="button"
              onClick={() =>
                onPlay({
                  id: `${alert.id}-old`,
                  note_id: share.note_id,
                  note_title: alert.old_note_title || "",
                  commitment_text: alert.title || "",
                  start_time: alert.old_start_time ?? 0,
                })
              }
              className="mt-2 inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 font-mono text-[10px] text-slate-300 hover:border-indigo-400/60 hover:text-white"
            >
              <Play className="h-2.5 w-2.5 fill-current" />
              {formatClock(Number(alert.old_start_time ?? 0))}
            </button>
          ) : null}
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3">
          <div className="text-[10px] uppercase tracking-wide text-slate-500">
            Latest
          </div>
          <div className="mt-1 truncate text-xs font-medium text-slate-200">
            {alert.new_note_title || "Unknown meeting"}
          </div>
          <div className="text-[11px] text-slate-400">{newSpeaker}</div>
          {canPlay(alert.new_note_id, alert.new_start_time) ? (
            <button
              type="button"
              onClick={() =>
                onPlay({
                  id: `${alert.id}-new`,
                  note_id: share.note_id,
                  note_title: alert.new_note_title || "",
                  commitment_text: alert.title || "",
                  start_time: alert.new_start_time ?? 0,
                })
              }
              className="mt-2 inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1 font-mono text-[10px] text-slate-300 hover:border-indigo-400/60 hover:text-white"
            >
              <Play className="h-2.5 w-2.5 fill-current" />
              {formatClock(Number(alert.new_start_time ?? 0))}
            </button>
          ) : null}
        </div>
      </div>
    </li>
  );
}
