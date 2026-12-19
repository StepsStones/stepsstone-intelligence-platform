import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  KeyRound,
  Mail,
  Paperclip,
  RefreshCw,
} from "lucide-react";
import { apiClient } from "../api/client";
import type { AutomationExecutionItem, EmailReadinessSummary } from "../types/intelligence";

interface AutomationReportsPanelProps {
  execution: AutomationExecutionItem | null;
  emailReadiness?: EmailReadinessSummary | null;
  onRefreshed: () => void;
}

function formatUtcTimestamp(ts: string | null | undefined): string {
  if (!ts) return "Not attempted";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

export const AutomationReportsPanel: React.FC<AutomationReportsPanelProps> = ({
  execution,
  emailReadiness,
  onRefreshed,
}) => {
  const [adminKeyInput, setAdminKeyInput] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "error" | "success"; text: string } | null>(null);

  if (!execution && !emailReadiness) {
    return null;
  }

  const configuredRecipients = emailReadiness
    ? emailReadiness.configured_recipient_count + emailReadiness.configured_cc_count
    : 0;

  // Compact readiness strip when no automation cycle has executed yet
  if (!execution && emailReadiness) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2 text-slate-700">
          <Mail className="h-4 w-4 text-slate-500" />
          <span className="font-semibold text-slate-900">Management Email Readiness:</span>
          <span
            className={`rounded-md px-2 py-0.5 font-medium ${
              emailReadiness.smtp_enabled
                ? emailReadiness.configured
                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                  : "bg-amber-50 text-amber-800 border border-amber-200"
                : "bg-slate-100 text-slate-600 border border-slate-200"
            }`}
          >
            {emailReadiness.smtp_enabled
              ? emailReadiness.configured
                ? "SMTP Enabled & Ready"
                : "SMTP Enabled (Config Incomplete)"
              : "SMTP Disabled"}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-slate-600">
          <span>
            Configured recipients:{" "}
            <strong className="text-slate-900 tabular-nums">{configuredRecipients}</strong>
          </span>
          <span>
            Security mode: <strong className="text-slate-800">{emailReadiness.security_mode}</strong>
          </span>
          {emailReadiness.smtp_enabled && emailReadiness.issues.length > 0 && (
            <span className="text-amber-700 font-medium">{emailReadiness.issues[0]}</span>
          )}
        </div>
      </div>
    );
  }

  if (!execution) {
    return null;
  }

  const reportStep = execution.steps.find((s) => s.step_name === "report_generation");
  const consStep = execution.steps.find((s) => s.step_name === "consolidated_report");
  const emailStep = execution.steps.find((s) => s.step_name === "email_delivery");
  const links = execution.project_report_links || [];
  const generatedCount = links.filter((l) => l.report_status === "generated").length;
  const skippedCount = links.filter((l) => l.report_status === "skipped_unchanged").length;
  const failedLinks = links.filter((l) => l.report_status === "failed");
  const cons = execution.consolidated_report;

  const emailDeliveries = execution.email_deliveries || [];
  const sentEmailCount = emailDeliveries.filter((d) => d.delivery_status === "sent").length;
  const failedEmails = emailDeliveries.filter((d) => d.delivery_status === "failed");
  const lastEmailAttempt = emailDeliveries
    .map((d) => d.last_attempt_at || d.sent_at)
    .filter((v): v is string => Boolean(v))
    .sort()
    .pop();
  const safeEmailFailureReason =
    failedEmails[failedEmails.length - 1]?.error_message ||
    emailStep?.error_message ||
    null;

  const consolidatedPdfAttached = emailDeliveries.some((d) =>
    (d.attached_files_json || []).some((f) => f.kind === "consolidated")
  );
  const linksFallbackUsed = emailDeliveries.some((d) => d.links_fallback_used);
  const consolidatedAttachLabel = consolidatedPdfAttached
    ? linksFallbackUsed
      ? "Attached (Links for oversized items)"
      : "Attached cleanly"
    : linksFallbackUsed
    ? "Authenticated Link Only"
    : cons?.pdf_file_path
    ? "PDF Ready (Not emailed)"
    : "Unavailable";

  const hasReportFailures =
    failedLinks.length > 0 ||
    cons?.generation_status === "failed" ||
    reportStep?.status === "failed" ||
    consStep?.status === "failed";

  const hasEmailFailures =
    failedEmails.length > 0 ||
    execution.email_delivery_status === "failed" ||
    execution.email_delivery_status === "partial_failure" ||
    emailStep?.status === "failed";

  const triggerDownload = async (apiPath: string, filename: string, label: string) => {
    if (!adminKeyInput.trim()) {
      setFeedback({
        type: "error",
        text: "Enter your session Automation Admin Key to download authenticated PDFs.",
      });
      return;
    }
    setBusyAction(label);
    setFeedback(null);
    try {
      const blob = await apiClient.downloadAutomationPdfBlob(apiPath, adminKeyInput.trim());
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to download PDF.",
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRetryFailedReports = async () => {
    if (!adminKeyInput.trim()) {
      setFeedback({
        type: "error",
        text: "Enter your session Automation Admin Key to safely retry failed report steps.",
      });
      return;
    }
    setBusyAction("retry-reports");
    setFeedback(null);
    try {
      await apiClient.retryAutomationReports(execution.id, adminKeyInput.trim());
      setFeedback({
        type: "success",
        text: `Retried failed report steps cleanly for execution #${execution.id}.`,
      });
      onRefreshed();
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Report retry failed.",
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRetryFailedEmails = async () => {
    if (!adminKeyInput.trim()) {
      setFeedback({
        type: "error",
        text: "Enter your session Automation Admin Key to safely retry failed email deliveries.",
      });
      return;
    }
    setBusyAction("retry-emails");
    setFeedback(null);
    try {
      await apiClient.retryAutomationEmails(execution.id, adminKeyInput.trim());
      setFeedback({
        type: "success",
        text: `Retried failed email deliveries for execution #${execution.id} without resending delivered recipients.`,
      });
      onRefreshed();
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Email retry failed.",
      });
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <FileText className="h-4 w-4 text-brand-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Automated Cycle Reports &amp; Management Email Delivery
            </h3>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700">
              Exec #{execution.id} • {execution.status.replace(/_/g, " ")}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Report step: <span className="font-medium text-slate-700">{reportStep?.status || "pending"}</span> • Consolidated brief:{" "}
            <span className="font-medium text-slate-700">{cons?.generation_status || consStep?.status || "pending"}</span> • Email step:{" "}
            <span className="font-medium text-slate-700">{emailStep?.status || execution.email_delivery_status.replace(/_/g, " ")}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <KeyRound className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="password"
              value={adminKeyInput}
              onChange={(e) => setAdminKeyInput(e.target.value)}
              placeholder="Session Admin Key..."
              aria-label="Session Automation Admin Key"
              className="w-44 rounded-lg border border-slate-300 py-1.5 pl-8 pr-2.5 text-xs text-slate-800 placeholder-slate-400 focus:border-brand-500 focus:outline-none"
            />
          </div>

          {cons?.pdf_file_path && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() =>
                triggerDownload(
                  `/automation/executions/${execution.id}/reports/consolidated/pdf`,
                  `stepsstone_consolidated_exec_${execution.id}.pdf`,
                  "consolidated"
                )
              }
              className="inline-flex items-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50 px-3 py-1.5 text-xs font-medium text-brand-700 hover:bg-brand-100 disabled:opacity-60"
            >
              <Download className="h-3.5 w-3.5" />
              Consolidated PDF
            </button>
          )}

          {hasReportFailures && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={handleRetryFailedReports}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${busyAction === "retry-reports" ? "animate-spin" : ""}`} />
              Retry Failed Reports
            </button>
          )}

          {hasEmailFailures && (
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={handleRetryFailedEmails}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100 disabled:opacity-60"
            >
              <Mail className="h-3.5 w-3.5" />
              Retry Failed Emails
            </button>
          )}
        </div>
      </div>

      {feedback && (
        <div
          className={`rounded-lg border px-3 py-2 text-xs ${
            feedback.type === "error"
              ? "border-rose-200 bg-rose-50 text-rose-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Report Metrics Row */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
          <div className="text-[11px] text-slate-500">Individual Generated</div>
          <div className="mt-0.5 text-base font-bold tabular-nums text-slate-900">{generatedCount}</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
          <div className="text-[11px] text-slate-500">Skipped (Unchanged)</div>
          <div className="mt-0.5 text-base font-bold tabular-nums text-slate-700">{skippedCount}</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
          <div className="text-[11px] text-slate-500">Failed Reports</div>
          <div className="mt-0.5 text-base font-bold tabular-nums text-rose-700">{failedLinks.length}</div>
        </div>
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
          <div className="text-[11px] text-slate-500">Consolidated Coverage &amp; Size</div>
          <div className="mt-0.5 text-sm font-bold tabular-nums text-slate-900">
            {cons
              ? `${cons.projects_covered_count} proj / 12 loc • ${
                  cons.pdf_size_bytes ? `${(cons.pdf_size_bytes / 1024).toFixed(1)} KB` : "No PDF"
                }`
              : "Pending"}
          </div>
          {cons && (
            <div className="text-[10px] text-slate-500 truncate">
              v2.0-management • {formatUtcTimestamp(cons.generated_at)}
            </div>
          )}
        </div>
      </div>

      {/* Phase 6.4 Management Email Delivery Status Grid */}
      <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {execution.email_delivery_status === "sent" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            ) : hasEmailFailures ? (
              <AlertTriangle className="h-4 w-4 text-rose-600" />
            ) : (
              <Mail className="h-4 w-4 text-slate-500" />
            )}
            <span className="text-xs font-semibold text-slate-900">Management Email Delivery</span>
            <span className="rounded bg-white px-2 py-0.5 text-[11px] font-medium border border-slate-200 text-slate-700 capitalize">
              {execution.email_delivery_status.replace(/_/g, " ")}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1">
              <Paperclip className="h-3 w-3 text-slate-400" />
              Consolidated PDF: <strong className="text-slate-800">{consolidatedAttachLabel}</strong>
            </span>
            <span>
              Last attempt: <strong className="text-slate-800">{formatUtcTimestamp(lastEmailAttempt)}</strong>
            </span>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-2.5 text-xs">
          <div className="rounded border border-slate-200 bg-white px-3 py-2">
            <div className="text-[11px] text-slate-500">Configured Recipients</div>
            <div className="mt-0.5 font-bold tabular-nums text-slate-900">{configuredRecipients}</div>
          </div>
          <div className="rounded border border-slate-200 bg-white px-3 py-2">
            <div className="text-[11px] text-slate-500">Delivered Count</div>
            <div className="mt-0.5 font-bold tabular-nums text-emerald-700">{sentEmailCount}</div>
          </div>
          <div className="rounded border border-slate-200 bg-white px-3 py-2">
            <div className="text-[11px] text-slate-500">Failed Recipients</div>
            <div className="mt-0.5 font-bold tabular-nums text-rose-700">{failedEmails.length}</div>
          </div>
        </div>

        {safeEmailFailureReason && (
          <div className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
            <span className="font-semibold">Email Delivery Error: </span>
            {safeEmailFailureReason}
          </div>
        )}
      </div>

      {links.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {links
            .filter((l) => l.pdf_file_path)
            .slice(0, 8)
            .map((l) => (
              <button
                key={l.id}
                type="button"
                disabled={busyAction !== null}
                onClick={() =>
                  triggerDownload(
                    `/automation/executions/${execution.id}/reports/projects/${l.project_id}/pdf`,
                    `stepsstone_exec_${execution.id}_project_${l.project_id}_v${l.version_number || 1}.pdf`,
                    `proj-${l.project_id}`
                  )
                }
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3 w-3 text-slate-500" />
                Project #{l.project_id} PDF (v{l.version_number || 1})
              </button>
            ))}
        </div>
      )}

      {(failedLinks.length > 0 || cons?.error_message || reportStep?.error_message) && (
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-xs text-rose-900 space-y-1">
          <div className="flex items-center gap-1.5 font-semibold">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            <span>Report Generation Errors</span>
          </div>
          {failedLinks.map((f) => (
            <div key={f.id}>
              Project #{f.project_id}: {f.error_message || "Failed"}
            </div>
          ))}
          {cons?.error_message && <div>Consolidated report: {cons.error_message}</div>}
          {!failedLinks.length && !cons?.error_message && reportStep?.error_message && (
            <div>{reportStep.error_message}</div>
          )}
        </div>
      )}
    </div>
  );
};
