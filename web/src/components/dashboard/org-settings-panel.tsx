"use client";

import { useEffect, useState } from "react";
import { Loader2, Lock, Save, ShieldCheck } from "lucide-react";
import { apiErrorMessage } from "@/lib/api";
import { useApiClient } from "@/lib/client";
import type { OrgSettings } from "@/lib/types";

export function OrgSettingsPanel({ isAdmin }: { isAdmin: boolean }) {
  const api = useApiClient();
  const [settings, setSettings] = useState<OrgSettings | null>(null);
  const [retentionDays, setRetentionDays] = useState(30);
  const [zeroDataRetention, setZeroDataRetention] = useState(true);
  const [slackWebhookUrl, setSlackWebhookUrl] = useState("");
  const [customWebhookUrl, setCustomWebhookUrl] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!isAdmin) return;
    let cancelled = false;
    api
      .getOrgSettings()
      .then((response) => {
        if (cancelled) return;
        setSettings(response);
        setRetentionDays(response.retention_days ?? 30);
        setZeroDataRetention(Boolean(response.zero_data_retention));
        setSlackWebhookUrl(response.slack_webhook_url ?? "");
        setCustomWebhookUrl(response.custom_webhook_url ?? "");
        setError(null);
      })
      .catch((loadError) => {
        if (!cancelled) setError(apiErrorMessage(loadError));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, isAdmin]);

  if (!isAdmin) {
    return (
      <section className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-6">
        <div className="flex items-center gap-2 text-slate-200">
          <Lock className="h-4 w-4 text-amber-300" />
          <h2 className="text-sm font-semibold">Admin-only privacy settings</h2>
        </div>
        <p className="mt-2 text-sm text-slate-500">
          Your Clerk organization role does not include <code>org:admin</code>.
          Ask an organization admin to change retention or zero-data-retention
          policy.
        </p>
      </section>
    );
  }

  const save = async () => {
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const updated = await api.updateOrgSettings({
        retention_days: retentionDays,
        zero_data_retention: zeroDataRetention,
        slack_webhook_url: slackWebhookUrl.trim(),
        custom_webhook_url: customWebhookUrl.trim(),
      });
      setSettings(updated);
      setRetentionDays(updated.retention_days ?? retentionDays);
      setZeroDataRetention(Boolean(updated.zero_data_retention));
      setSlackWebhookUrl(updated.slack_webhook_url ?? "");
      setCustomWebhookUrl(updated.custom_webhook_url ?? "");
      setSaved(true);
    } catch (saveError) {
      setError(apiErrorMessage(saveError));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-800/80 bg-slate-900/40">
      <header className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-300" />
          <h2 className="text-sm font-semibold text-slate-100">
            Privacy &amp; Retention
          </h2>
        </div>
        {settings?.updated_at ? (
          <span className="text-[10px] text-slate-500">
            updated {new Date(settings.updated_at).toLocaleString()}
          </span>
        ) : null}
      </header>

      <div className="space-y-5 p-4">
        {loading ? (
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading organization policy…
          </div>
        ) : (
          <>
            <div>
              <label
                htmlFor="retention-days"
                className="text-xs font-medium uppercase tracking-wide text-slate-400"
              >
                Audio retention window
              </label>
              <div className="mt-2 flex items-center gap-2">
                <input
                  id="retention-days"
                  type="number"
                  min={1}
                  max={3650}
                  value={retentionDays}
                  onChange={(event) =>
                    setRetentionDays(Number(event.target.value) || 1)
                  }
                  className="w-24 rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200 outline-none focus:border-indigo-400"
                />
                <span className="text-sm text-slate-400">days</span>
              </div>
              <p className="mt-1.5 text-xs text-slate-500">
                Raw audio older than this window is deleted by the nightly
                retention worker. Transcripts and verified decisions are kept,
                and notes with an active share link are skipped.
              </p>
            </div>

            <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-800 bg-slate-950/40 p-3">
              <input
                type="checkbox"
                checked={zeroDataRetention}
                onChange={(event) =>
                  setZeroDataRetention(event.target.checked)
                }
                className="mt-0.5 h-4 w-4 rounded border-slate-600 bg-slate-900 accent-indigo-500"
              />
              <span>
                <span className="block text-sm font-medium text-slate-200">
                  Zero data retention
                </span>
                <span className="mt-0.5 block text-xs text-slate-500">
                  Sends <code>mip_opt_out=true</code> to Deepgram so meeting
                  audio is excluded from model-improvement training.
                </span>
              </span>
            </label>

            <div className="space-y-4 border-t border-slate-800/80 pt-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                  Outgoing integrations
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  When a meeting finishes processing, we POST a JSON summary,
                  commitments, and contradiction alerts to these URLs. Leave a
                  field blank to disable it.
                </p>
              </div>

              <div>
                <label
                  htmlFor="slack-webhook-url"
                  className="text-xs font-medium uppercase tracking-wide text-slate-400"
                >
                  Slack webhook URL
                </label>
                <input
                  id="slack-webhook-url"
                  type="url"
                  inputMode="url"
                  placeholder="https://hooks.slack.com/services/…"
                  value={slackWebhookUrl}
                  onChange={(event) => setSlackWebhookUrl(event.target.value)}
                  className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-indigo-400"
                />
              </div>

              <div>
                <label
                  htmlFor="custom-webhook-url"
                  className="text-xs font-medium uppercase tracking-wide text-slate-400"
                >
                  Custom webhook URL
                </label>
                <input
                  id="custom-webhook-url"
                  type="url"
                  inputMode="url"
                  placeholder="https://example.com/hooks/meetings"
                  value={customWebhookUrl}
                  onChange={(event) => setCustomWebhookUrl(event.target.value)}
                  className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-2 text-sm text-slate-200 outline-none placeholder:text-slate-600 focus:border-indigo-400"
                />
              </div>
            </div>

            {error ? (
              <p className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                {error}
              </p>
            ) : null}
            {saved ? (
              <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
                Privacy policy saved.
              </p>
            ) : null}

            <button
              type="button"
              onClick={() => void save()}
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-400 disabled:opacity-40"
            >
              {saving ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              Save policy
            </button>
          </>
        )}
      </div>
    </section>
  );
}
