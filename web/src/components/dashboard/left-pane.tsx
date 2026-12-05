"use client";

import {
  AlertTriangle,
  AudioLines,
  Crown,
  ListChecks,
  Mic,
  Plus,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { OrganizationSwitcher, UserButton } from "@clerk/nextjs";
import type { NoteSummary } from "@/lib/types";
import { cn, formatRelative, statusMeta } from "@/lib/utils";
import type { DashboardTab, NavItem } from "./types";

const DEV_AUTH_BYPASS =
  process.env.NEXT_PUBLIC_DEV_BYPASS_AUTH === "true";

const NAV_ITEMS: NavItem[] = [
  { id: "meetings", label: "Meetings" },
  { id: "commitments", label: "All Commitments" },
  { id: "alerts", label: "Contradiction Alerts" },
  { id: "memory", label: "Cross-Meeting AI Memory" },
  { id: "privacy", label: "Privacy Settings" },
];

const NAV_ICONS = {
  meetings: Mic,
  commitments: ListChecks,
  alerts: AlertTriangle,
  memory: Sparkles,
  privacy: ShieldCheck,
} as const;

interface LeftPaneProps {
  notes: NoteSummary[];
  selectedId: string | null;
  onSelect: (noteId: string) => void;
  activeTab: DashboardTab;
  onTabChange: (tab: DashboardTab) => void;
  onNewRecording: () => void;
  orgRole: string | null;
  isAdmin: boolean;
  loading?: boolean;
}

export function LeftPane({
  notes,
  selectedId,
  onSelect,
  activeTab,
  onTabChange,
  onNewRecording,
  orgRole,
  isAdmin,
  loading = false,
}: LeftPaneProps) {
  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-slate-800/80 bg-slate-950/50 lg:h-full lg:w-[260px] lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between gap-2 px-3 py-3">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/20 ring-1 ring-indigo-400/40">
            <AudioLines className="h-4 w-4 text-indigo-300" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold text-slate-100">Vocalis</div>
            <div className="text-[10px] uppercase tracking-wide text-slate-500">
              Command Center
            </div>
          </div>
        </div>
        {DEV_AUTH_BYPASS ? (
          <span className="rounded-md bg-emerald-500/15 px-2 py-1 text-[10px] font-semibold text-emerald-300">
            DEV
          </span>
        ) : (
          <UserButton />
        )}
      </div>

      <div className="px-3 pb-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-1.5">
          {DEV_AUTH_BYPASS ? (
            <div className="px-2 py-1 text-xs text-slate-400">
              Dev workspace ·{" "}
              {process.env.NEXT_PUBLIC_DEV_ORG_ID || "org_dev_default"}
            </div>
          ) : (
            <OrganizationSwitcher />
          )}
        </div>
        <div className="mt-2 flex items-center gap-1.5 px-1 text-[10px] text-slate-500">
          {isAdmin ? (
            <>
              <Crown className="h-3 w-3 text-amber-300" />
              <span className="text-amber-300">org:admin</span>
              <span>· admin actions enabled</span>
            </>
          ) : (
            <>
              <ShieldCheck className="h-3 w-3" />
              <span>{orgRole || "org:member"}</span>
              <span>· admin actions hidden</span>
            </>
          )}
        </div>
      </div>

      <div className="px-3 pb-3">
        <button
          type="button"
          onClick={onNewRecording}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-500 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-400"
        >
          <Plus className="h-4 w-4" />
          New Recording / Upload
        </button>
      </div>

      <nav className="space-y-0.5 px-2 pb-3">
        {NAV_ITEMS.map((item) => {
          const Icon = NAV_ICONS[item.id];
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onTabChange(item.id)}
              className={cn(
                "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium transition",
                active
                  ? "bg-indigo-500/15 text-indigo-200 ring-1 ring-inset ring-indigo-500/30"
                  : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200",
              )}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </button>
          );
        })}
      </nav>

      <div className="flex items-center justify-between border-t border-slate-800/80 px-3 py-2">
        <span className="text-[10px] font-medium uppercase tracking-wide text-slate-500">
          Live meetings
        </span>
        <span className="rounded-full bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
          {notes.length}
        </span>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2 lg:flex-none lg:max-h-[46vh]">
        {loading && notes.length === 0 ? (
          <div className="space-y-2 px-1">
            {[0, 1, 2].map((index) => (
              <div
                key={index}
                className="h-12 animate-pulse rounded-lg bg-slate-800/50"
              />
            ))}
          </div>
        ) : notes.length === 0 ? (
          <p className="px-2 py-6 text-center text-xs text-slate-500">
            No meetings yet. Upload or record your first meeting.
          </p>
        ) : (
          <ul className="space-y-1">
            {notes.map((note) => {
              const meta = statusMeta(note.status);
              const active = selectedId === note.id;
              return (
                <li key={note.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(note.id)}
                    className={cn(
                      "w-full rounded-lg border px-2.5 py-2 text-left transition",
                      active
                        ? "border-indigo-500/40 bg-indigo-500/10"
                        : "border-transparent hover:border-slate-800 hover:bg-slate-800/50",
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-2 text-xs font-medium text-slate-200">
                        {note.title || "Untitled Recording"}
                      </span>
                      <span
                        className={cn("mt-1 h-1.5 w-1.5 shrink-0 rounded-full", meta.dot)}
                      />
                    </div>
                    <div className="mt-1 flex items-center justify-between gap-2">
                      <span className="text-[10px] text-slate-500">
                        {formatRelative(note.created_at)}
                      </span>
                      <span className={cn("text-[10px] font-medium", meta.text)}>
                        {meta.label}
                      </span>
                    </div>
                    {note.status === "failed" && note.error_message ? (
                      <p className="mt-1 line-clamp-1 text-[10px] text-rose-400">
                        {note.error_message}
                      </p>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </aside>
  );
}
