import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Clock, Download, RefreshCw, ShieldCheck } from "lucide-react";

const API_BASE =
  (import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1") +
  "/search-intelligence";

export const SearchIntelligenceAutomationPanel: React.FC = () => {
  const [status, setStatus] = useState<Record<string, any> | null>(null);
  const [preview, setPreview] = useState<Record<string, any> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/automation/status`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setStatus(await res.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Search Intelligence automation status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const handlePreview = async () => {
    try {
      const res = await fetch(`${API_BASE}/automation/preview`, { method: "POST" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setPreview(await res.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate dry-run preview.");
    }
  };

  return (
    <section className="rounded-2xl border border-brand-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-sm font-bold text-ss-ink">
              Module 2 — Search Intelligence Automation (Isolated)
            </h2>
            <span
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                status?.schedule_enabled
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : "border-slate-200 bg-slate-100 text-slate-600"
              }`}
            >
              <Clock className="h-3 w-3" />
              {status?.schedule_enabled ? "Schedule Active (15-Day)" : "Schedule Disabled (Default)"}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[10px] font-semibold text-sky-700">
              <ShieldCheck className="h-3 w-3" />
              Read-Only Google Ads
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Separate workflow key (<code>search_intelligence_15day</code>). Module 1 schedules &amp; AI budgets are unaffected.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handlePreview}
            className="h-8 rounded-lg border border-ss-accent bg-ss-accent-soft px-3 text-xs font-semibold text-amber-900 hover:bg-amber-100"
          >
            Preview Collection &amp; Email
          </button>
          <a
            href={`${API_BASE}/export/report.pdf`}
            className="inline-flex h-8 items-center gap-1 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white hover:bg-brand-700"
          >
            <Download className="h-3.5 w-3.5" />
            PDF
          </a>
          <a
            href={`${API_BASE}/export/report.xlsx`}
            className="inline-flex h-8 items-center gap-1 rounded-lg border border-brand-600 bg-white px-3 text-xs font-semibold text-brand-700 hover:bg-brand-50"
          >
            <Download className="h-3.5 w-3.5" />
            Excel
          </a>
          <button
            type="button"
            onClick={loadStatus}
            className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {error && (
        <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </div>
      )}

      {status && (
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
          {[
            { label: "Active Keywords", value: status.freshness?.active_keywords ?? "—" },
            { label: "With Monthly History", value: status.keywords_with_monthly_history ?? "—" },
            { label: "Pending", value: status.freshness?.pending_keywords ?? "—" },
            { label: "Freshness", value: status.freshness?.freshness_status ?? "—" },
            { label: "Est. API Requests", value: status.estimated_api_requests ?? "—" },
            { label: "SMTP Configured", value: status.smtp_configured ? "Yes" : "No" },
          ].map((c) => (
            <div key={c.label} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                {c.label}
              </div>
              <div className="mt-0.5 text-sm font-bold text-slate-900">{c.value}</div>
            </div>
          ))}
        </div>
      )}

      {preview && (
        <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5 text-xs">
          <div className="flex items-center gap-1.5 font-bold text-emerald-900">
            <CheckCircle2 className="h-4 w-4" />
            Dry-Run Preview (Zero External Calls Executed)
          </div>
          <p className="mt-1 font-semibold text-slate-800">
            Subject: {preview.email_preview?.subject}
          </p>
          <pre className="mt-1.5 whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-2.5 font-sans text-[11px] text-slate-700">
            {preview.email_preview?.body}
          </pre>
        </div>
      )}
    </section>
  );
};
