import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Coins,
  Download,
  Eye,
  FileText,
  KeyRound,
  Layers,
  Mail,
  MapPin,
  PauseCircle,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Webhook,
  Wrench,
  XCircle,
} from "lucide-react";
import { apiClient } from "../../api/client";
import type {
  AutomationDashboardResponse,
  ExecutionHistoryEntry,
} from "../../types/intelligence";
import { AutomationCharts } from "./AutomationCharts";
import { ExecutionDetailModal } from "./ExecutionDetailModal";
import { SearchIntelligenceAutomationPanel } from "./SearchIntelligenceAutomationPanel";

function formatUtc(ts: string | null | undefined): string {
  if (!ts) return "Not scheduled / unavailable";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

function statusPillClasses(statusVal: string): string {
  const s = statusVal.toLowerCase();
  if (["completed", "sent", "active", "active_and_verified", "verified"].includes(s)) {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (["running", "queued", "scheduled", "configured_but_inactive", "configured"].includes(s)) {
    return "border-sky-200 bg-sky-50 text-sky-800";
  }
  if (["paused", "completed_with_errors", "partial_failure", "disabled"].includes(s)) {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }
  if (["failed", "budget_exhausted", "connection_error", "unconfigured"].includes(s)) {
    return "border-rose-200 bg-rose-50 text-rose-800";
  }
  return "border-slate-200 bg-slate-100 text-slate-700";
}

export const AutomationControlCentreView: React.FC = () => {
  const [dashboard, setDashboard] = useState<AutomationDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adminKey, setAdminKey] = useState("");
  const [pauseReasonInput, setPauseReasonInput] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ type: "error" | "success"; text: string } | null>(null);
  const [coverageTab, setCoverageTab] = useState<"locations" | "categories" | "tasks">("locations");
  const [selectedExecution, setSelectedExecution] = useState<ExecutionHistoryEntry | null>(null);
  const [showReportPreview, setShowReportPreview] = useState(false);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.getAutomationDashboard();
      setDashboard(data);
      if (selectedExecution) {
        const refreshed = data.executions_history.find(
          (item) => item.execution.id === selectedExecution.execution.id
        );
        if (refreshed) setSelectedExecution(refreshed);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Automation Control Centre.");
    } finally {
      setLoading(false);
    }
  }, [selectedExecution]);

  useEffect(() => {
    loadDashboard();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const requireKey = (): string | null => {
    const trimmed = adminKey.trim();
    if (!trimmed) {
      setBanner({
        type: "error",
        text: "Enter your Session Automation Admin Key in the top control bar to execute protected operations.",
      });
      return null;
    }
    return trimmed;
  };

  const runAdminAction = async (
    actionName: string,
    fn: (key: string) => Promise<unknown>,
    successMsg: string
  ) => {
    const key = requireKey();
    if (!key) return;
    setBusyAction(actionName);
    setBanner(null);
    try {
      await fn(key);
      setBanner({ type: "success", text: successMsg });
      await loadDashboard();
    } catch (err) {
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "Action failed.",
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownloadPdf = async (apiPath: string, filename: string, label: string) => {
    const key = requireKey();
    if (!key) return;
    setBusyAction(label);
    setBanner(null);
    try {
      const blob = await apiClient.downloadAutomationPdfBlob(apiPath, key);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to download PDF.",
      });
    } finally {
      setBusyAction(null);
    }
  };

  if (loading && !dashboard) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500 shadow-sm">
        Loading Automation Control Centre telemetry...
      </div>
    );
  }

  if (error && !dashboard) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800 space-y-3">
        <div className="flex items-center gap-2 font-semibold">
          <AlertTriangle className="h-4 w-4" />
          <span>Unable to load Automation Control Centre</span>
        </div>
        <p>{error}</p>
        <button
          type="button"
          onClick={loadDashboard}
          className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-100"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!dashboard) return null;

  const {
    overview,
    schedule,
    research_monitoring: research,
    executions_history: executions,
    historical_research_runs: historicalRuns,
    failed_executions: failedExecutions,
    reports_overview: reports,
    email_monitoring: emailMon,
    budget_monitoring: budgetMon,
    n8n_integration: n8n,
  } = dashboard;

  const activeExecEntry = executions.find((e) =>
    ["scheduled", "queued", "running"].includes(e.execution.status)
  );

  return (
    <div className="space-y-6">
      {/* Control Toolbar & Session Admin Key */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-brand-600" />
            <h2 className="text-base font-bold text-slate-900">
              Automation Control Centre
            </h2>
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold uppercase ${statusPillClasses(
                overview.overall_status
              )}`}
            >
              {overview.overall_status}
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-0.5">
            Snapshot generated {formatUtc(dashboard.generated_at)} • Strictly backed by PostgreSQL telemetry (zero live AI or email triggers)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <KeyRound className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="password"
              value={adminKey}
              onChange={(e) => setAdminKey(e.target.value)}
              placeholder="Session Admin Key..."
              aria-label="Session Automation Admin Key"
              className="w-48 rounded-lg border border-slate-300 py-1.5 pl-8 pr-2.5 text-xs text-slate-800 placeholder-slate-400 focus:border-brand-500 focus:outline-none"
            />
          </div>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              runAdminAction(
                "manual-single-run",
                (key) =>
                  apiClient.startManualSingleResearch(key, {
                    background: true,
                    generate_reports: true,
                    send_email: false,
                  }),
                "Triggered Manual Single-Request Infrastructure Research (1 Astra request • ₹50 cap)."
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <PlayCircle className="h-3.5 w-3.5" />
            Run Manual Research (₹50 Cap)
          </button>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={() =>
              runAdminAction(
                "recover-stale",
                (key) => apiClient.recoverAutomation(key),
                "Checked and recovered stale/interrupted executions cleanly."
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            <Wrench className="h-3.5 w-3.5 text-slate-500" />
            Recover Stale Jobs
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={loadDashboard}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between rounded-xl border px-4 py-3 text-xs font-medium ${
            banner.type === "error"
              ? "border-rose-200 bg-rose-50 text-rose-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

      {/* A. Automation Overview KPI Cards */}
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Overall Status</div>
          <div className="mt-1 text-sm font-bold capitalize text-slate-900">
            {overview.overall_status}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            Exec: {overview.current_execution_status || "None"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Interval</div>
          <div className="mt-1 text-sm font-bold text-slate-900 tabular-nums">
            Every {overview.interval_days}d
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            {overview.is_enabled ? "Enabled" : "Disabled"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Last Execution</div>
          <div className="mt-1 text-xs font-semibold text-slate-900">
            {overview.last_execution_at ? formatUtc(overview.last_execution_at) : "Never"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Next Scheduled</div>
          <div className="mt-1 text-xs font-semibold text-slate-900">
            {overview.next_scheduled_at ? formatUtc(overview.next_scheduled_at) : "Not set"}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Total Runs</div>
          <div className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
            {overview.total_executions}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Completed</div>
          <div className="mt-1 text-lg font-bold text-emerald-700 tabular-nums">
            {overview.completed_executions}
          </div>
          {overview.completed_with_errors_executions > 0 && (
            <div className="text-[10px] text-amber-700">
              +{overview.completed_with_errors_executions} partial
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Failed Runs</div>
          <div className="mt-1 text-lg font-bold text-rose-700 tabular-nums">
            {overview.failed_executions}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] font-medium text-slate-500">Running</div>
          <div className="mt-1 text-lg font-bold text-sky-700 tabular-nums">
            {overview.running_executions}
          </div>
        </div>
      </section>

      {/* B. Schedule Management & Section 5: n8n Integration Readiness */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Schedule Management + Pause/Resume */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <CalendarClock className="h-4 w-4 text-brand-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                Schedule Management &amp; Controls
              </h3>
            </div>
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${
                schedule.is_paused
                  ? "border-amber-200 bg-amber-50 text-amber-800"
                  : schedule.is_enabled
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-slate-200 bg-slate-100 text-slate-700"
              }`}
            >
              {schedule.is_paused ? "Paused" : schedule.is_enabled ? "Enabled" : "Disabled"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Rolling Schedule Cadence</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                Every {schedule.interval_days} days (UTC Rolling Window)
              </div>
              <div className="text-[10px] text-slate-500">
                Persisted next_run_at tracking (not fixed DOM cron)
              </div>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Current Execution State</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {overview.current_execution_status || "Idle (No automation run)"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Last Scheduled Trigger</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatUtc(schedule.last_scheduled_at)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Next Scheduled Run (next_run_at)</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {formatUtc(schedule.next_scheduled_at)}
              </div>
              <div className="text-[10px] text-slate-500">
                {schedule.is_enabled ? "Armed when unpaused" : "Inactive until enabled"}
              </div>
            </div>
          </div>

          {schedule.is_paused && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <span className="font-semibold">Pause Reason: </span>
              {overview.pause_reason || "Paused by administrator"}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {!schedule.is_paused ? (
              <>
                <input
                  type="text"
                  value={pauseReasonInput}
                  onChange={(e) => setPauseReasonInput(e.target.value)}
                  placeholder="Optional pause reason..."
                  aria-label="Optional pause reason"
                  className="w-48 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-800 placeholder-slate-400 focus:border-brand-500 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() =>
                    runAdminAction(
                      "pause",
                      (key) => apiClient.pauseAutomation(key, pauseReasonInput),
                      "Scheduled automation paused safely (execution history preserved)."
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-60"
                >
                  <PauseCircle className="h-3.5 w-3.5" />
                  Pause Schedule
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() =>
                  runAdminAction(
                    "resume",
                    (key) => apiClient.resumeAutomation(key),
                    "Scheduled automation resumed cleanly."
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-60"
              >
                <PlayCircle className="h-3.5 w-3.5" />
                Resume Schedule
              </button>
            )}

            {activeExecEntry && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() =>
                  runAdminAction(
                    `cancel-${activeExecEntry.execution.id}`,
                    (key) => apiClient.cancelAutomationExecution(activeExecEntry.execution.id, key),
                    `Cancelled active execution #${activeExecEntry.execution.id}.`
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-60"
              >
                <XCircle className="h-3.5 w-3.5" />
                Cancel Active (#{activeExecEntry.execution.id})
              </button>
            )}
          </div>
        </div>

        {/* Dedicated n8n Integration Readiness */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Webhook className="h-4 w-4 text-sky-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                n8n Integration Readiness
              </h3>
            </div>
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${statusPillClasses(
                n8n.activation_status
              )}`}
            >
              {n8n.activation_label}
            </span>
          </div>

          <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
            {n8n.status_note}
          </p>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Webhook Auth &amp; Secrets</div>
              <div className="mt-1 space-y-0.5 text-[11px] text-slate-800">
                <div>
                  Primary Secret:{" "}
                  <strong>{n8n.webhook_secret_configured ? "Configured" : "Not Set"}</strong>
                </div>
                <div>
                  HMAC Signing:{" "}
                  <strong>{n8n.hmac_signing_configured ? "Enabled" : "Optional / Off"}</strong>
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Expected 15-Day Schedule</div>
              <div className="mt-1 font-semibold text-slate-900">
                Every {n8n.expected_interval_days}d rolling UTC
              </div>
              <div className="text-[11px] text-slate-500">
                Verified in n8n: {n8n.n8n_workflow_active_verified ? "Yes" : "No"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Last Successful Webhook</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {n8n.last_successful_trigger_at
                  ? `${formatUtc(n8n.last_successful_trigger_at)} (#${n8n.last_successful_execution_id})`
                  : "None recorded"}
              </div>
            </div>

            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
              <div className="text-slate-500">Last Failed Trigger</div>
              <div className="mt-0.5 font-semibold text-rose-700">
                {n8n.last_failed_trigger_at
                  ? `${formatUtc(n8n.last_failed_trigger_at)} (#${n8n.last_failed_execution_id})`
                  : "None recorded"}
              </div>
              {n8n.last_failed_reason && (
                <div className="truncate text-[10px] text-rose-600">{n8n.last_failed_reason}</div>
              )}
            </div>
          </div>

          <div className="text-[11px] text-slate-500">
            Endpoint: <code className="text-slate-700">{n8n.webhook_endpoint}</code>
          </div>
        </div>
      </section>

      {/* Visual Charts */}
      <AutomationCharts executions={executions} budget={budgetMon.summary} />

      {/* C. Research Monitoring (12 Locations, 13 Categories & Failed Tasks) */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2">
              <MapPin className="h-4 w-4 text-emerald-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                Research Coverage &amp; Evidence Monitoring
              </h3>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              {research.totals.monitored_locations_count} Monitored Locations •{" "}
              {research.totals.planner_categories_count ?? 13} Research Plan Categories ({research.totals.categories_count} Total Active/DB Categories) •{" "}
              {research.totals.officially_verified_projects}/{research.totals.total_projects} Verified Official •{" "}
              <span className="font-medium text-amber-700">
                Single-Request Sweeps Report Partial Coverage
              </span>
            </p>
          </div>

          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-1 text-xs">
            <button
              type="button"
              onClick={() => setCoverageTab("locations")}
              className={`rounded-md px-3 py-1 font-semibold ${
                coverageTab === "locations" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
              }`}
            >
              {research.totals.monitored_locations_count} Locations
            </button>
            <button
              type="button"
              onClick={() => setCoverageTab("categories")}
              className={`rounded-md px-3 py-1 font-semibold ${
                coverageTab === "categories" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
              }`}
            >
              {research.totals.categories_count} Categories
            </button>
            <button
              type="button"
              onClick={() => setCoverageTab("tasks")}
              className={`rounded-md px-3 py-1 font-semibold ${
                coverageTab === "tasks" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
              }`}
            >
              Failed Tasks ({research.totals.failed_tasks_count})
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 text-xs">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
            <div className="text-slate-500">Auto Discovered</div>
            <div className="font-bold text-slate-900 tabular-nums text-sm">
              {research.totals.automation_projects_discovered}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
            <div className="text-slate-500">New Created</div>
            <div className="font-bold text-emerald-700 tabular-nums text-sm">
              {research.totals.automation_projects_created}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
            <div className="text-slate-500">Existing Updated</div>
            <div className="font-bold text-brand-700 tabular-nums text-sm">
              {research.totals.automation_projects_updated}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
            <div className="text-slate-500">Duplicates Skipped</div>
            <div className="font-bold text-slate-700 tabular-nums text-sm">
              {research.totals.automation_duplicates_skipped}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
            <div className="text-slate-500">Partial / Unverified DB</div>
            <div className="font-bold text-amber-700 tabular-nums text-sm">
              {research.totals.partially_verified_projects + research.totals.unverified_projects}
            </div>
          </div>
        </div>

        {coverageTab === "locations" && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3 py-2">Location</th>
                  <th className="px-3 py-2">District / Corridor</th>
                  <th className="px-3 py-2 text-right">Total</th>
                  <th className="px-3 py-2 text-right">Verified</th>
                  <th className="px-3 py-2 text-right">Direct Scope</th>
                  <th className="px-3 py-2">Last Researched</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {research.locations.map((loc) => (
                  <tr key={loc.location_id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-semibold text-slate-900">{loc.location_name}</td>
                    <td className="px-3 py-2 text-slate-600">
                      {loc.district || "—"} • {loc.corridor || "—"}
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums">
                      {loc.total_projects}
                    </td>
                    <td className="px-3 py-2 text-right text-emerald-700 tabular-nums">
                      {loc.verified_projects}
                    </td>
                    <td className="px-3 py-2 text-right text-sky-700 tabular-nums">
                      {loc.direct_scope_projects}
                    </td>
                    <td className="px-3 py-2 text-slate-500">{formatUtc(loc.last_researched_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {coverageTab === "categories" && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3 py-2">Infrastructure Category</th>
                  <th className="px-3 py-2 text-right">Projects</th>
                  <th className="px-3 py-2 text-right">Verified</th>
                  <th className="px-3 py-2 text-right">Incomplete Metadata</th>
                  <th className="px-3 py-2 text-right">Conflicts</th>
                  <th className="px-3 py-2">Last Researched</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {research.categories.map((cat) => (
                  <tr key={cat.category} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-semibold text-slate-900">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span>{cat.category}</span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-medium border ${
                            cat.in_active_research_plan !== false
                              ? "border-sky-200 bg-sky-50 text-sky-700"
                              : "border-slate-200 bg-slate-100 text-slate-600"
                          }`}
                        >
                          {cat.category_role || (cat.in_active_research_plan !== false ? "Active Research Plan" : "Legacy DB Category")}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums">
                      {cat.total_projects}
                    </td>
                    <td className="px-3 py-2 text-right text-emerald-700 tabular-nums">
                      {cat.verified_projects}
                    </td>
                    <td className="px-3 py-2 text-right text-amber-700 tabular-nums">
                      {cat.incomplete_projects}
                    </td>
                    <td className="px-3 py-2 text-right text-rose-700 tabular-nums">
                      {cat.conflicting_claims_projects}
                    </td>
                    <td className="px-3 py-2 text-slate-500">{formatUtc(cat.last_researched_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {coverageTab === "tasks" && (
          <div className="space-y-2">
            {research.failed_tasks.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
                No failed or incomplete automation research tasks recorded.
              </div>
            ) : (
              research.failed_tasks.map((task, idx) => (
                <div
                  key={`${task.task_type}-${idx}`}
                  className="flex flex-col justify-between gap-1 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 text-xs sm:flex-row sm:items-center"
                >
                  <div>
                    <span className="font-semibold text-rose-900">{task.task_label}</span>{" "}
                    <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-700 border border-slate-200 mr-1">
                      {task.task_scope === "historical_module1" ? "Historical Module 1" : "Automation"}
                    </span>
                    <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-rose-700 border border-rose-200">
                      {task.status}
                    </span>
                    {task.error_message && (
                      <p className="text-[11px] text-rose-800 mt-0.5">{task.error_message}</p>
                    )}
                  </div>
                  <span className="text-[11px] text-rose-700 shrink-0">
                    {formatUtc(task.occurred_at)}
                  </span>
                </div>
              ))
            )}
          </div>
        )}
      </section>

      {/* D. Execution History + Failure Recovery Queue */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-brand-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Execution History &amp; Failure Recovery ({executions.length})
            </h3>
          </div>
          {failedExecutions.length > 0 && (
            <span className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-800">
              {failedExecutions.length} Execution(s) Requiring Attention
            </span>
          )}
        </div>

        {executions.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
            0 Phase 6 automation cycle executions recorded (no fabricated history). Historical manual Module 1 runs appear separately below.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3 py-2">Exec ID / Trigger</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Started / Completed</th>
                  <th className="px-3 py-2 text-right">Astra / Search</th>
                  <th className="px-3 py-2 text-right">Disc / Upd / Partial</th>
                  <th className="px-3 py-2 text-right">Tokens (In/Out/Reas)</th>
                  <th className="px-3 py-2 text-right">Est / Actual INR (₹50 Cap)</th>
                  <th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {executions.map((entry) => {
                  const ex = entry.execution;
                  const sTele = ex.execution_summary?.single_request_telemetry;
                  const partialCnt = sTele?.partially_verified_count ?? 0;
                  const missingCnt = sTele?.missing_information?.length ?? 0;
                  const estInr = ex.estimated_cost_inr ?? sTele?.estimated_cost_inr ?? null;
                  const actInr = ex.actual_cost_inr ?? sTele?.actual_reported_cost_inr ?? null;
                  const canRetryRes =
                    ["failed", "completed_with_errors"].includes(ex.status) &&
                    !ex.budget_exhausted &&
                    (ex.astra_requests_used ?? 0) === 0;
                  return (
                    <tr key={ex.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2.5 font-bold text-slate-900">
                        #{ex.id}
                        <div className="text-[10px] font-semibold uppercase text-sky-700">
                          {ex.trigger_category || ex.trigger_source}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span
                          className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${statusPillClasses(
                            ex.status
                          )}`}
                        >
                          {ex.status.replace(/_/g, " ")}
                        </span>
                        {sTele?.coverage_completeness && (
                          <div className="mt-0.5 text-[10px] text-amber-700">
                            {sTele.coverage_completeness} coverage • {missingCnt} missing info
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-slate-600">
                        <div>{formatUtc(ex.started_at)}</div>
                        <div className="text-[10px] text-slate-400">
                          {entry.duration_seconds !== null ? `${entry.duration_seconds}s` : "In progress"}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-slate-800">
                        {ex.astra_requests_used ?? 0} / 1 req
                        <div className="text-[10px] text-slate-500">
                          {ex.model_name || "gpt-6.2-astra"} •{" "}
                          {ex.web_search_tool_calls !== null && ex.web_search_tool_calls !== undefined
                            ? `${ex.web_search_tool_calls}`
                            : "n/a"}
                          {ex.web_search_call_limit !== null && ex.web_search_call_limit !== undefined
                            ? `/${ex.web_search_call_limit} search`
                            : " searches"}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-slate-800">
                        {ex.projects_discovered} / {ex.projects_updated} / {partialCnt}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-slate-700">
                        {ex.total_tokens !== null && ex.total_tokens !== undefined
                          ? `${ex.total_tokens.toLocaleString()} tot`
                          : "Unavail."}
                        <div className="text-[10px] text-slate-500">
                          In {ex.input_tokens ?? "—"}/{ex.input_token_limit ?? "—"} • Out{" "}
                          {ex.output_tokens ?? "—"}/{ex.output_token_limit ?? "—"} • Reas{" "}
                          {ex.reasoning_tokens ?? "—"}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-slate-700">
                        <div>
                          {ex.estimated_max_cost_inr !== null && ex.estimated_max_cost_inr !== undefined
                            ? `Max ₹${ex.estimated_max_cost_inr}`
                            : estInr !== null
                              ? `Est ₹${estInr}`
                              : "Est Unavail."}
                        </div>
                        <div className="text-[10px] text-slate-500">
                          {actInr !== null
                            ? `Reported ₹${actInr}`
                            : estInr !== null
                              ? `Est ₹${estInr} (Unverified)`
                              : "Actual Unavail."}{" "}
                          • Cap ₹{ex.budget_cap_inr ?? "50.00"}
                        </div>
                        {ex.budget_stop_reason && (
                          <div className="text-[10px] text-rose-700 max-w-[200px] truncate ml-auto" title={ex.budget_stop_reason}>
                            Blocked: {ex.budget_stop_reason}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setSelectedExecution(entry)}
                          className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                        >
                          <Eye className="h-3 w-3" /> Details
                        </button>
                        {canRetryRes && (
                          <button
                            type="button"
                            disabled={busyAction !== null}
                            onClick={() =>
                              runAdminAction(
                                `retry-res-${ex.id}`,
                                (key) => apiClient.retryAutomationResearch(ex.id, key),
                                `Retried failed research tasks for execution #${ex.id}.`
                              )
                            }
                            className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
                          >
                            <RotateCcw className="h-3 w-3" /> Retry Research
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Historical Module 1 Research Runs (strictly separated from Phase 6 Automation Executions) */}
      {historicalRuns && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Historical Module 1 Research Runs ({historicalRuns.total_runs})
              </h3>
              <p className="text-xs text-slate-500">
                Completed: {historicalRuns.completed_runs} • Failed: {historicalRuns.failed_runs} •
                Running: {historicalRuns.running_runs} • Preserved separately from Phase 6 automation cycles
              </p>
            </div>
            <span className="text-[11px] font-medium text-slate-600">
              +{historicalRuns.projects_created_total} Created / ~{historicalRuns.projects_updated_total} Updated
            </span>
          </div>

          {historicalRuns.runs.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
              No historical Module 1 research runs recorded.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3 py-2">Run ID</th>
                    <th className="px-3 py-2">Origin</th>
                    <th className="px-3 py-2">Trigger / Scope</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Started</th>
                    <th className="px-3 py-2 text-right">Disc / New / Upd</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {historicalRuns.runs.slice(0, 12).map((rr) => (
                    <tr key={rr.id} className="hover:bg-slate-50">
                      <td className="px-3 py-2 font-bold text-slate-900">#{rr.id}</td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${
                            rr.is_automation_linked
                              ? "border-sky-200 bg-sky-50 text-sky-800"
                              : "border-slate-200 bg-slate-100 text-slate-700"
                          }`}
                        >
                          {rr.is_automation_linked
                            ? `Automation Exec #${rr.linked_automation_execution_id}`
                            : "Pre-Automation Manual"}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-slate-600">
                        {rr.trigger_type} • {rr.run_scope}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${statusPillClasses(
                            rr.status
                          )}`}
                        >
                          {rr.status}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-slate-500">{formatUtc(rr.started_at)}</td>
                      <td className="px-3 py-2 text-right tabular-nums text-slate-800">
                        {rr.projects_discovered} / {rr.projects_created} / {rr.projects_updated}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* E. Reports & F. Email Delivery Monitoring */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* E. Reports & PDF Management */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-brand-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Reports &amp; PDF Management
            </h3>
          </div>

          {reports.portfolio_report_summary && (
            <div className="rounded-lg border border-slate-200 bg-slate-50/90 p-3 text-xs space-y-2">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold text-slate-900 truncate">
                    {reports.portfolio_report_summary.report_title}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    Version: {reports.portfolio_report_summary.report_version} • Date:{" "}
                    {reports.portfolio_report_summary.report_date
                      ? formatUtc(reports.portfolio_report_summary.report_date)
                      : "Stored snapshot"}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => setShowReportPreview((v) => !v)}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                  >
                    <Eye className="h-3 w-3" /> {showReportPreview ? "Hide Preview" : "Preview"}
                  </button>
                  {reports.portfolio_report_summary.download_path && (
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() =>
                        handleDownloadPdf(
                          reports.portfolio_report_summary!.download_path!,
                          "stepsstone_consolidated_management_report.pdf",
                          "port-dl"
                        )
                      }
                      className="inline-flex items-center gap-1 rounded border border-brand-200 bg-brand-50 px-2.5 py-1 text-[11px] font-semibold text-brand-700 hover:bg-brand-100"
                    >
                      <Download className="h-3 w-3" /> PDF
                    </button>
                  )}
                </div>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px] text-slate-700">
                <div>
                  <span className="text-slate-500">Coverage: </span>
                  <span className="font-semibold">
                    {reports.portfolio_report_summary.projects_covered} projects /{" "}
                    {reports.portfolio_report_summary.locations_covered} locations
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">PDF Size: </span>
                  <span className="font-semibold tabular-nums">
                    {reports.portfolio_report_summary.pdf_size_bytes
                      ? `${(reports.portfolio_report_summary.pdf_size_bytes / 1024).toFixed(1)} KB`
                      : "Unavailable"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Gen / Email Status: </span>
                  <span className="font-semibold capitalize">
                    {reports.portfolio_report_summary.generation_status.replace(/_/g, " ")} /{" "}
                    {reports.portfolio_report_summary.email_delivery_status.replace(/_/g, " ")}
                  </span>
                </div>
              </div>
              <div className="text-[11px] text-slate-600">
                <span className="font-semibold text-slate-700">Source-Link Availability: </span>
                {reports.portfolio_report_summary.source_links_total} stored link(s) (
                {reports.portfolio_report_summary.official_sources_total} official across{" "}
                {reports.portfolio_report_summary.projects_with_official_source}/
                {reports.portfolio_report_summary.projects_covered} projects;{" "}
                {reports.portfolio_report_summary.projects_missing_official_source} missing official
                project-specific doc).
              </div>
              {showReportPreview && (
                <div className="rounded border border-slate-200 bg-white p-2.5 text-[11px] text-slate-700 space-y-1">
                  <div className="font-semibold text-slate-900">
                    Premium Management PDF Structure Preview ({reports.portfolio_report_summary.report_version})
                  </div>
                  <p>
                    Max 10 Pages (Portrait A4) • Page 1: Executive KPIs, Vector Charts &amp; TOC • Page 2:
                    12-Location Stacked Chart &amp; Highlights • Page 3: All {reports.portfolio_report_summary.locations_covered}{" "}
                    Locations Matrix • Page 4: Location Impact Analysis • Pages 5–6: Priority Project Cards (A–F) • Pages 7–8: Remaining {reports.portfolio_report_summary.projects_covered}-Project Portfolio • Page 9:
                    Official Source Register • Page 10: AI Intelligence &amp; Watchlist.
                  </p>
                </div>
              )}
            </div>
          )}

          {reports.consolidated_reports.length === 0 && reports.individual_reports.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-500">
              No scheduled automation cycle PDFs generated yet (stored portfolio summary shown above).
            </div>
          ) : (
            <div className="space-y-3 text-xs">
              {reports.consolidated_reports.slice(0, 5).map((cr) => (
                <div
                  key={cr.id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-900 truncate">{cr.report_title}</div>
                    <div className="text-[11px] text-slate-500">
                      Exec #{cr.execution_id} • {cr.projects_covered_count} projects / 12 locations •{" "}
                      {cr.pdf_size_bytes ? `${(cr.pdf_size_bytes / 1024).toFixed(1)} KB` : "No PDF"} •{" "}
                      {formatUtc(cr.generated_at)} • {cr.generation_status}
                    </div>
                  </div>
                  {cr.pdf_file_path && (
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() =>
                        handleDownloadPdf(
                          `/automation/executions/${cr.execution_id}/reports/consolidated/pdf`,
                          `stepsstone_consolidated_exec_${cr.execution_id}.pdf`,
                          `cons-dl-${cr.id}`
                        )
                      }
                      className="inline-flex shrink-0 items-center gap-1 rounded border border-brand-200 bg-brand-50 px-2.5 py-1 text-[11px] font-semibold text-brand-700 hover:bg-brand-100"
                    >
                      <Download className="h-3 w-3" /> PDF
                    </button>
                  )}
                </div>
              ))}

              {reports.individual_reports.length > 0 && (
                <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                  {reports.individual_reports.slice(0, 6).map((ir) => (
                    <div key={ir.id} className="flex items-center justify-between gap-2 px-3 py-2">
                      <div className="min-w-0">
                        <div className="font-medium text-slate-800 truncate">
                          {ir.project_name} (v{ir.version_number || 1})
                        </div>
                        <div className="text-[10px] text-slate-500">
                          Exec #{ir.execution_id} • {ir.report_status} • {formatUtc(ir.generated_at)}
                        </div>
                      </div>
                      {ir.download_path && (
                        <button
                          type="button"
                          disabled={busyAction !== null}
                          onClick={() =>
                            handleDownloadPdf(
                              ir.download_path!,
                              `stepsstone_exec_${ir.execution_id}_project_${ir.project_id}_v${ir.version_number || 1}.pdf`,
                              `ind-dl-${ir.id}`
                            )
                          }
                          className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                        >
                          <Download className="h-3 w-3" /> PDF
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        {/* F. Email Delivery Monitoring */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Mail className="h-4 w-4 text-emerald-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                Email Delivery Monitoring
              </h3>
            </div>
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${statusPillClasses(
                emailMon.latest_delivery_status
              )}`}
            >
              {emailMon.latest_delivery_status.replace(/_/g, " ")}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="text-slate-500">Configured Sender</div>
              <div className="mt-0.5 font-semibold text-slate-900 truncate">
                {emailMon.readiness.from_email || "Unconfigured"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="text-slate-500">Configured Recipients (AUTOMATION_TO_EMAILS)</div>
              <div className="mt-0.5 font-semibold text-slate-900 tabular-nums">
                {emailMon.readiness.configured_recipient_count} TO +{" "}
                {emailMon.readiness.configured_cc_count} CC
              </div>
              {emailMon.readiness.configured_to_emails && emailMon.readiness.configured_to_emails.length > 0 && (
                <div className="mt-0.5 truncate text-[10px] text-slate-600">
                  {emailMon.readiness.configured_to_emails.join(", ")}
                </div>
              )}
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="text-slate-500">Delivered / Failed</div>
              <div className="mt-0.5 font-semibold text-slate-900 tabular-nums">
                <span className="text-emerald-700">{emailMon.latest_sent_count} sent</span> /{" "}
                <span className="text-rose-700">{emailMon.latest_failed_count} failed</span>
              </div>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="text-slate-500">SMTP Connection Status</div>
              <div className="mt-0.5 font-semibold text-slate-900">
                {emailMon.readiness.smtp_enabled ? "Enabled" : "Disabled"} •{" "}
                {emailMon.readiness.smtp_host || "Unconfigured"}:{emailMon.readiness.smtp_port} (
                {emailMon.readiness.security_mode.toUpperCase()})
              </div>
              <div className="mt-0.5 text-[10px] text-slate-600">
                Auth: {emailMon.readiness.smtp_auth_configured ? "Configured" : "Missing"} • Last
                Cycle Email:{" "}
                {emailMon.last_delivery_at ? formatUtc(emailMon.last_delivery_at) : "Never sent"}
              </div>
            </div>
          </div>

          {emailMon.latest_test_delivery && (
            <div className="rounded-lg border border-sky-200 bg-sky-50/70 p-3 text-xs space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-900">Latest System Email Test</span>
                  <span className="rounded border border-sky-300 bg-white px-1.5 py-0.5 text-[10px] font-semibold uppercase text-sky-800">
                    {emailMon.latest_test_delivery.delivery_classification || "email_delivery_test"} (Not Scheduled Run)
                  </span>
                </div>
                <span
                  className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${statusPillClasses(
                    emailMon.latest_test_delivery.delivery_status
                  )}`}
                >
                  {emailMon.latest_test_delivery.delivery_status}
                </span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] text-slate-700">
                <div>
                  <span className="text-slate-500">Sender: </span>
                  <span className="font-medium">
                    {emailMon.latest_test_delivery.provider_response_json?.from_email ||
                      emailMon.readiness.from_email ||
                      "—"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Recipient: </span>
                  <span className="font-medium">
                    {emailMon.latest_test_delivery.recipient_email || "—"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Attachment: </span>
                  <span className="font-medium">
                    {emailMon.latest_test_delivery.attached_files_json?.[0]?.filename || "PDF"} (
                    {emailMon.latest_test_delivery.attachment_total_bytes
                      ? `${(emailMon.latest_test_delivery.attachment_total_bytes / 1024).toFixed(1)} KB`
                      : "Unavailable"}
                    )
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Delivered At: </span>
                  <span className="font-medium">
                    {emailMon.latest_test_delivery.sent_at
                      ? formatUtc(emailMon.latest_test_delivery.sent_at)
                      : formatUtc(emailMon.latest_test_delivery.last_attempt_at)}
                  </span>
                </div>
              </div>
              <div className="text-[11px] text-slate-600">
                <span className="font-semibold text-slate-700">SMTP Response: </span>
                {emailMon.latest_test_delivery.provider_response_json?.status_code
                  ? `SMTP ${emailMon.latest_test_delivery.provider_response_json.status_code} (${emailMon.latest_test_delivery.provider_response_json.server_reply || "OK"})`
                  : emailMon.latest_test_delivery.error_message || "Recorded"}
              </div>
            </div>
          )}

          {emailMon.readiness.issues.length > 0 && (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <span className="font-semibold">SMTP Readiness Issues: </span>
              {emailMon.readiness.issues.join(" • ")}
            </div>
          )}

          {emailMon.safe_error_message && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
              <span className="font-semibold">Latest Delivery Error: </span>
              {emailMon.safe_error_message}
            </div>
          )}

          {emailMon.latest_execution_id &&
            (emailMon.latest_failed_count > 0 ||
              ["failed", "partial_failure"].includes(emailMon.latest_delivery_status)) && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() =>
                  runAdminAction(
                    "retry-email-panel",
                    (key) => apiClient.retryAutomationEmails(emailMon.latest_execution_id!, key),
                    `Retried failed email deliveries for execution #${emailMon.latest_execution_id}.`
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100"
              >
                <Mail className="h-3.5 w-3.5" />
                Retry Failed Recipients Only
              </button>
            )}
        </div>
      </section>

      {/* G. API Budget Monitoring */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
          <div className="flex items-center gap-2">
            <Coins className="h-4 w-4 text-emerald-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              API Budget &amp; Cost Telemetry ({budgetMon.summary.billing_month})
            </h3>
          </div>
          {budgetMon.summary.is_budget_exhausted ? (
            <span className="inline-flex items-center gap-1 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-800">
              <ShieldAlert className="h-3.5 w-3.5" /> Budget Exhausted
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-800">
              <ShieldCheck className="h-3.5 w-3.5" /> Within Configured Limits
            </span>
          )}
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6 text-xs">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Per-Trigger Ceiling</div>
            <div className="mt-1 font-bold text-slate-900">
              ₹{budgetMon.summary.single_execution_budget_inr ?? "50.00"} / run
            </div>
            <div className="text-[10px] text-slate-500">
              Rem:{" "}
              {budgetMon.current_execution_usage.remaining_execution_budget_inr !== null &&
              budgetMon.current_execution_usage.remaining_execution_budget_inr !== undefined
                ? `₹${budgetMon.current_execution_usage.remaining_execution_budget_inr}`
                : "₹50.00"}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Auto Monthly (₹100 Cap)</div>
            <div className="mt-1 font-bold text-slate-900 tabular-nums">
              ₹{budgetMon.summary.automatic_spent_inr ?? "0.00"} / ₹
              {budgetMon.summary.automatic_monthly_budget_inr ?? "100.00"}
            </div>
            <div className="text-[10px] text-emerald-700">
              Auto Rem: ₹{budgetMon.summary.automatic_remaining_inr ?? "100.00"}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Manual Spend (Isolated)</div>
            <div className="mt-1 font-bold text-slate-900 tabular-nums">
              ₹{budgetMon.summary.manual_spent_inr ?? "0.00"} ({budgetMon.summary.manual_requests_count ?? 0} req)
            </div>
            <div className="text-[10px] text-slate-500">Does not reduce ₹100 auto cap</div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Latest Astra &amp; Web Searches</div>
            <div className="mt-1 font-bold text-slate-900 tabular-nums">
              {budgetMon.current_execution_usage.astra_requests_used ?? 0} / 1 req •{" "}
              {budgetMon.current_execution_usage.web_search_tool_calls ?? "—"} /{" "}
              {budgetMon.current_execution_usage.web_search_call_limit ?? "—"} search
            </div>
            <div className="text-[10px] text-slate-500 uppercase">
              {budgetMon.current_execution_usage.trigger_category || "Manual/Auto"} •{" "}
              {budgetMon.current_execution_usage.model_name || "gpt-6.2-astra"}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Est Max vs Reported INR</div>
            <div className="mt-1 font-bold text-slate-900 tabular-nums">
              {budgetMon.current_execution_usage.estimated_max_cost_inr !== null &&
              budgetMon.current_execution_usage.estimated_max_cost_inr !== undefined
                ? `Max Est ₹${budgetMon.current_execution_usage.estimated_max_cost_inr}`
                : budgetMon.current_execution_usage.estimated_cost_inr !== null &&
                    budgetMon.current_execution_usage.estimated_cost_inr !== undefined
                  ? `Est ₹${budgetMon.current_execution_usage.estimated_cost_inr}`
                  : "Est Unavail."}
            </div>
            <div className="text-[10px] text-slate-500">
              {budgetMon.current_execution_usage.actual_cost_inr !== null
                ? `Provider Reported ₹${budgetMon.current_execution_usage.actual_cost_inr}`
                : budgetMon.current_execution_usage.estimated_cost_inr !== null
                  ? `Run Est ₹${budgetMon.current_execution_usage.estimated_cost_inr} (Provider Unavail.)`
                  : "Provider Cost: Unavailable"}
            </div>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="text-slate-500">Tokens (Actual / Limits)</div>
            <div className="mt-1 font-bold text-slate-900 tabular-nums">
              {budgetMon.current_execution_usage.total_tokens !== null
                ? `${budgetMon.current_execution_usage.total_tokens.toLocaleString()} tok`
                : "Pre-Run Limits"}
            </div>
            <div className="text-[10px] text-slate-500">
              In {budgetMon.current_execution_usage.input_tokens ?? "—"}/
              {budgetMon.current_execution_usage.input_token_limit ?? "—"} • Out{" "}
              {budgetMon.current_execution_usage.output_tokens ?? "—"}/
              {budgetMon.current_execution_usage.output_token_limit ?? "—"} • Reas{" "}
              {budgetMon.current_execution_usage.reasoning_tokens ?? "—"}
            </div>
          </div>
        </div>

        {/* Before-Execution Preflight Token & ₹50 Budget Guard */}
        {budgetMon.preflight_preview && (
          <div
            className={`rounded-lg border p-3 text-xs space-y-2 ${
              budgetMon.preflight_preview.allowed
                ? "border-emerald-200 bg-emerald-50/70"
                : "border-amber-300 bg-amber-50/80"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold text-slate-900">
                Pre-Execution Token Budget Plan ({budgetMon.preflight_preview.model_name} •{" "}
                {budgetMon.preflight_preview.allowed ? "READY <= ₹50 CAP" : "FAIL-CLOSED BLOCKED"})
              </div>
              <span className="text-[11px] font-semibold text-slate-700 tabular-nums">
                Est Max Cost (Local Estimate):{" "}
                {budgetMon.preflight_preview.estimated_max_inr !== null
                  ? `₹${budgetMon.preflight_preview.estimated_max_inr} INR`
                  : "Unavailable"}{" "}
                (Safe target: ₹{budgetMon.preflight_preview.safe_target_inr ?? "45.00"} / ₹
                {budgetMon.preflight_preview.execution_budget_cap_inr ?? "50.00"})
              </span>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px] text-slate-700 tabular-nums">
              <div>
                <span className="text-slate-500">Input Token Limit: </span>
                <span className="font-semibold">
                  {budgetMon.preflight_preview.input_token_limit?.toLocaleString() ?? "Blocked"}
                </span>
              </div>
              <div>
                <span className="text-slate-500">Output+Reasoning Limit: </span>
                <span className="font-semibold">
                  {budgetMon.preflight_preview.output_token_limit?.toLocaleString() ?? "Blocked"}
                </span>
              </div>
              <div>
                <span className="text-slate-500">Web-Search Call Limit: </span>
                <span className="font-semibold">
                  {budgetMon.preflight_preview.web_search_call_limit ?? "Blocked"} calls
                </span>
              </div>
              <div>
                <span className="text-slate-500">Astra Requests Permitted: </span>
                <span className="font-semibold">1 max (0 retries)</span>
              </div>
            </div>
            {budgetMon.preflight_preview.reason && (
              <div className="rounded border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] font-medium text-rose-900">
                Blocking Reason: {budgetMon.preflight_preview.reason}
              </div>
            )}
            {budgetMon.current_execution_usage.budget_stop_reason &&
              budgetMon.current_execution_usage.budget_stop_reason !==
                budgetMon.preflight_preview.reason && (
                <div className="rounded border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] font-medium text-rose-900">
                  Latest Execution Stop Reason:{" "}
                  {budgetMon.current_execution_usage.budget_stop_reason}
                </div>
              )}
          </div>
        )}

        <p className="text-[11px] text-slate-500">{budgetMon.summary.cap_limitation_note}</p>

        {budgetMon.recent_logs.length > 0 && (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3 py-1.5">Operation</th>
                  <th className="px-3 py-1.5">Status</th>
                  <th className="px-3 py-1.5 text-right">Tokens</th>
                  <th className="px-3 py-1.5 text-right">USD / INR</th>
                  <th className="px-3 py-1.5">Recorded</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {budgetMon.recent_logs.slice(0, 6).map((log) => (
                  <tr key={log.id}>
                    <td className="px-3 py-1.5 font-medium text-slate-800">{log.operation_type}</td>
                    <td className="px-3 py-1.5">
                      <span className="inline-flex items-center gap-1 text-slate-700">
                        <CheckCircle2 className="h-3 w-3 text-slate-400" />
                        {log.request_status}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {log.total_tokens !== null ? log.total_tokens.toLocaleString() : "Unavailable"}
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {log.actual_cost_usd ? `$${log.actual_cost_usd}` : "Unavail."}
                      {log.actual_cost_inr ? ` / ₹${log.actual_cost_inr}` : ""}
                    </td>
                    <td className="px-3 py-1.5 text-slate-500">{formatUtc(log.recorded_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ExecutionDetailModal
        entry={selectedExecution}
        busyAction={busyAction}
        onClose={() => setSelectedExecution(null)}
        onDownloadPdf={handleDownloadPdf}
        onCancelExecution={(id) =>
          runAdminAction(
            `cancel-modal-${id}`,
            (key) => apiClient.cancelAutomationExecution(id, key),
            `Cancelled execution #${id}.`
          )
        }
        onRetryResearch={(id) =>
          runAdminAction(
            `retry-res-modal-${id}`,
            (key) => apiClient.retryAutomationResearch(id, key),
            `Retried failed research tasks for execution #${id}.`
          )
        }
        onRetryReports={(id) =>
          runAdminAction(
            `retry-rpt-modal-${id}`,
            (key) => apiClient.retryAutomationReports(id, key),
            `Retried failed reports for execution #${id}.`
          )
        }
        onRetryEmails={(id) =>
          runAdminAction(
            `retry-mail-modal-${id}`,
            (key) => apiClient.retryAutomationEmails(id, key),
            `Retried failed email deliveries for execution #${id}.`
          )
        }
      />

      <SearchIntelligenceAutomationPanel />
    </div>
  );
};
