"use client";

import { Play } from "lucide-react";
import { cn, formatClock } from "@/lib/utils";

export function TimestampButton({
  seconds,
  speaker,
  onClick,
  active = false,
  className,
  title,
}: {
  seconds: number;
  speaker?: string | null;
  onClick: () => void;
  active?: boolean;
  className?: string;
  title?: string;
}) {
  return (
    <button
      type="button"
      title={title}
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border border-slate-700/70 bg-slate-800/60 px-2 py-1 font-mono text-[11px] text-slate-300 transition hover:border-indigo-400/60 hover:text-white",
        active && "border-indigo-400/70 bg-indigo-500/15 text-indigo-200",
        className,
      )}
    >
      <Play className="h-3 w-3 fill-current" />
      <span>{formatClock(seconds)}</span>
      {speaker ? <span className="text-slate-400">• {speaker}</span> : null}
    </button>
  );
}
