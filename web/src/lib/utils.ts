import type { NoteStatus, Utterance } from "./types";

export function cn(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(" ");
}

/** Formats seconds as `mm:ss` (or `h:mm:ss` for long recordings). */
export function formatClock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) {
    return "00:00";
  }
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (value: number) => String(value).padStart(2, "0");
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(secs)}`
    : `${pad(minutes)}:${pad(secs)}`;
}

export function formatDate(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function formatRelative(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const diffMs = Date.now() - date.getTime();
  const minutes = Math.round(diffMs / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days}d ago`;
  return formatDate(iso);
}

export function resolveSpeaker(
  speakerMap: Record<string, string> | null | undefined,
  speakerId?: string | null,
): string {
  if (!speakerId) return "Unknown speaker";
  return speakerMap?.[speakerId] || speakerId;
}

export function utteranceStart(utterance: Utterance): number {
  const value = utterance.start ?? utterance.start_time ?? 0;
  return Number.isFinite(value) ? Number(value) : 0;
}

export function utteranceEnd(utterance: Utterance): number {
  const value = utterance.end ?? utterance.end_time;
  if (value !== undefined && Number.isFinite(value)) return Number(value);
  return utteranceStart(utterance) + 4;
}

export function utteranceText(utterance: Utterance): string {
  return utterance.text ?? utterance.transcript ?? "";
}

export function utteranceSpeaker(utterance: Utterance): string {
  return utterance.speaker_id ?? utterance.speaker ?? "Speaker 1";
}

export interface StatusMeta {
  label: string;
  dot: string;
  text: string;
  chip: string;
}

export function statusMeta(status?: NoteStatus | string | null): StatusMeta {
  switch ((status || "ready").toLowerCase()) {
    case "uploading":
      return {
        label: "Uploading",
        dot: "bg-sky-400 animate-pulse",
        text: "text-sky-300",
        chip: "bg-sky-500/10 border-sky-500/30",
      };
    case "processing":
      return {
        label: "Processing",
        dot: "bg-amber-400 animate-pulse",
        text: "text-amber-300",
        chip: "bg-amber-500/10 border-amber-500/30",
      };
    case "failed":
      return {
        label: "Failed",
        dot: "bg-rose-500",
        text: "text-rose-300",
        chip: "bg-rose-500/10 border-rose-500/30",
      };
    default:
      return {
        label: "Ready",
        dot: "bg-emerald-400",
        text: "text-emerald-300",
        chip: "bg-emerald-500/10 border-emerald-500/30",
      };
  }
}

export function isActiveStatus(status?: string | null): boolean {
  const value = (status || "").toLowerCase();
  return value === "uploading" || value === "processing";
}

export function initials(name: string | null | undefined): string {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/).slice(0, 2);
  return parts.map((part) => part[0]?.toUpperCase() ?? "").join("") || "?";
}

export function severityClasses(severity?: string | null): string {
  switch ((severity || "medium").toLowerCase()) {
    case "high":
    case "critical":
      return "bg-rose-500/10 text-rose-300 border-rose-500/30";
    case "low":
      return "bg-sky-500/10 text-sky-300 border-sky-500/30";
    default:
      return "bg-amber-500/10 text-amber-300 border-amber-500/30";
  }
}
