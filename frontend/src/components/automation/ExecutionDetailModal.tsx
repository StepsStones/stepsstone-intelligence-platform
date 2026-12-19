import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  Mail,
  RefreshCw,
  RotateCcw,
  X,
  XCircle,
} from "lucide-react";
import type { ExecutionHistoryEntry } from "../../types/intelligence";

interface ExecutionDetailModalProps {
  entry: ExecutionHistoryEntry | null;
  busyAction: string | null;
  onClose: () => void;
  onDownloadPdf: (apiPath: string, filename: string, label: string) => void;
  onCancelExecution: (executionId: number) => void;
  onRetryResearch: (executionId: number) => void;
  onRetryReports: (executionId: number) => void;
  onRetryEmails: (executionId: number) => void;
}

function fmtDate(val: string | null | undefined): string {
  if (!val) return "Not recorded";
  const d = new Date(val);
  if (Number.isNaN(d.getTime())) return val;
  return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export const ExecutionDetailModal: React.FC<ExecutionDetailModalProps> = ({
  entry,
  busyAction,
  onClose,
  onDownloadPdf,
  onCancelExecution,
  onRetryResearch,
  onRetryReports,
  onRetryEmails,
}) => {
  if (!entry) return null;
  const ex = entry.execution;
  const isActive = ["scheduled", "queued", "running"].includes(ex.status);
  const canRetryResearch = ["failed", "completed_with_errors"].includes(ex.status) && !ex.budget_exhausted;
  const hasReportFail =
    ex.project_report_links.some((l) => l.report_status === "failed") ||
    ex.consolidated_report?.generation_status === "failed";
  const hasEmailFail =
    ex.email_deliveries.some((d) => d.delivery_status === "failed") ||
    ["failed", "partial_failure"].includes(ex.email_delivery_status);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
      <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-bold text-slate-900">
                Execution #{ex.id} Details
              </h3>
              <span className="rounded-md border border-slate-200 bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">
                {ex.status.replace(/_/g, " ")}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              UID: <code className="text-slate-700">{ex.execution_uid}</code> • Trigger:{" "}
              {ex.trigger_source} • Retries: {ex.retry_count ?? 0}/{ex.max_retries ?? 3}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close execution details"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="p-6 space-y-5 text-xs">
          {/* Summary Grid */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-slate-500">Started</div>
              <div className="mt-1 font-semibold text-slate-900">{fmtDate(ex.started_at)}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-slate-500">Completed</div>
              <div className="mt-1 font-semibold text-slate-900">{fmtDate(ex.completed_at)}</div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-slate-500">Duration</div>
              <div className="mt-1 font-semibold text-slate-900 tabular-nums">
                {entry.duration_seconds !== null ? `${entry.duration_seconds}s` : "Unavailable"}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="text-slate-500">Tokens &amp; Cost</div>
              <div className="mt-1 font-semibold text-slate-900 tabular-nums">
                {ex.total_tokens !== null && ex.total_tokens !== undefined
                  ? `${ex.total_tokens.toLocaleString()} tok`
                  : "Unavailable"}{" "}
                {ex.actual_cost_usd ? `($${ex.actual_cost_usd})` : ""}
              </div>
            </div>
          </div>

          {/* Authenticated Recovery & Actions */}
          <div className="flex flex-wrap items-center gap-2">
            {isActive && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onCancelExecution(ex.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 font-semibold text-rose-800 hover:bg-rose-100 disabled:opacity-60"
              >
                <XCircle className="h-3.5 w-3.5" />
                Cancel Execution
              </button>
            )}
            {canRetryResearch && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onRetryResearch(ex.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-60"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Retry Failed Research Tasks
              </button>
            )}
            {hasReportFail && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onRetryReports(ex.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-60"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Retry Failed Reports
              </button>
            )}
            {hasEmailFail && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => onRetryEmails(ex.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 font-semibold text-rose-900 hover:bg-rose-100 disabled:opacity-60"
              >
                <Mail className="h-3.5 w-3.5" />
                Retry Failed Emails
              </button>
            )}
            {entry.consolidated_pdf_ready && (
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() =>
                  onDownloadPdf(
                    `/automation/executions/${ex.id}/reports/consolidated/pdf`,
                    `stepsstone_consolidated_exec_${ex.id}.pdf`,
                    `cons-${ex.id}`
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 font-semibold text-brand-700 hover:bg-brand-100 disabled:opacity-60"
              >
                <Download className="h-3.5 w-3.5" />
                Consolidated PDF
              </button>
            )}
          </div>

          {ex.error_message && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-rose-900">
              <div className="flex items-center gap-1.5 font-semibold">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <span>Execution Error ({ex.error_category || "error"})</span>
              </div>
              <p className="mt-1">{ex.error_message}</p>
            </div>
          )}

          {/* Ordered Stage Pipeline */}
          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 mb-2">
              Pipeline Stage Telemetry
            </h4>
            <div className="divide-y divide-slate-200 rounded-lg border border-slate-200">
              {ex.steps.map((step) => (
                <div key={step.id} className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-center gap-2">
                    {step.status === "completed" ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    ) : step.status === "failed" || step.status === "budget_blocked" ? (
                      <XCircle className="h-4 w-4 text-rose-600" />
                    ) : (
                      <Clock className="h-4 w-4 text-slate-400" />
                    )}
                    <span className="font-semibold text-slate-800">
                      {step.step_order}. {step.step_name.replace(/_/g, " ")}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                      {step.status}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-500 flex flex-wrap items-center gap-3">
                    <span>Attempts: {step.attempt_count}</span>
                    {step.error_message && (
                      <span className="text-rose-700 font-medium max-w-md truncate">
                        {step.error_message}
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Individual Report Links */}
          {ex.project_report_links.length > 0 && (
            <div>
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 mb-2">
                Individual Project Reports ({ex.project_report_links.length})
              </h4>
              <div className="flex flex-wrap gap-2">
                {ex.project_report_links.map((lnk) => (
                  <button
                    key={lnk.id}
                    type="button"
                    disabled={!lnk.pdf_file_path || busyAction !== null}
                    onClick={() =>
                      onDownloadPdf(
                        `/automation/executions/${ex.id}/reports/projects/${lnk.project_id}/pdf`,
                        `stepsstone_exec_${ex.id}_project_${lnk.project_id}_v${lnk.version_number || 1}.pdf`,
                        `proj-${lnk.project_id}`
                      )
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <Download className="h-3 w-3 text-slate-500" />
                    Project #{lnk.project_id} (v{lnk.version_number || 1}) • {lnk.report_status}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
