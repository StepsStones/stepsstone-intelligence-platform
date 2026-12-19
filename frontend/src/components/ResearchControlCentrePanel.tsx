import React from "react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Ban,
  CheckCircle2,
  Coins,
  FileQuestion,
  Gavel,
  MapPin,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import type { ControlCentreMetrics } from "../types/intelligence";

interface ResearchControlCentrePanelProps {
  metrics: ControlCentreMetrics | null;
}

export const ResearchControlCentrePanel: React.FC<ResearchControlCentrePanelProps> = ({
  metrics,
}) => {
  if (!metrics) return null;

  const hasTokenTelemetry =
    metrics.token_usage_available === true && metrics.total_tokens !== null;
  const hasCostTelemetry = metrics.estimated_cost_usd !== null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-brand-600" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-slate-900">
            Research Quality & Lifecycle Control Centre
          </h2>
        </div>
        <span className="text-[11px] font-medium text-slate-500">
          Read-only telemetry • Official verification coverage:{" "}
          <span className="font-semibold text-slate-800">
            {metrics.evidence_verification_coverage_pct}%
          </span>
        </span>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Research Runs</span>
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.successful_runs} OK / {metrics.failed_runs} Failed
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            Total runs: {metrics.total_research_runs} • Running: {metrics.running_runs}
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Created / Updated</span>
            <RefreshCw className="h-3.5 w-3.5 text-brand-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            +{metrics.projects_created_total} / ~{metrics.projects_updated_total}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            Cumulative run output across {metrics.total_projects} projects
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Evidence Verification</span>
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.officially_verified_projects} Official
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            Secondary-only: {metrics.secondary_supported_projects} •{" "}
            {metrics.verification_discrepancy_projects_count} status flags
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Tender Events</span>
            <Gavel className="h-3.5 w-3.5 text-sky-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.tender_events_count} Events
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-0.5 text-rose-700">
              <Ban className="h-3 w-3" aria-hidden="true" />
              {metrics.cancelled_tenders_count} cancelled
            </span>
            <span>• {metrics.retendered_tenders_count} re-tendered</span>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Geographic Validation</span>
            <MapPin className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.projects_with_direct_scope ?? 0} Direct Scope
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            {metrics.projects_with_unverified_coordinates ?? 0} unverified coords •{" "}
            {metrics.chainage_mismatch_projects_count ?? 0} chainage flags
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>API Tokens & Est. Cost</span>
            <Coins className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {hasTokenTelemetry && metrics.total_tokens !== null
              ? `${metrics.total_tokens.toLocaleString()} tok`
              : "Unavailable"}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            {hasTokenTelemetry &&
            metrics.total_input_tokens !== null &&
            metrics.total_output_tokens !== null
              ? `In: ${metrics.total_input_tokens.toLocaleString()} • Out: ${metrics.total_output_tokens.toLocaleString()}`
              : "Token usage: Unavailable (no run telemetry)"}
            {" • "}
            {hasCostTelemetry
              ? `Cost: $${metrics.estimated_cost_usd}`
              : "Cost: Unavailable"}
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Conflicting Claims</span>
            <AlertTriangle className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.conflicting_claims_total} Claims
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            Across {metrics.projects_with_conflicting_claims} project(s)
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>Missing Evidence</span>
            <FileQuestion className="h-3.5 w-3.5 text-rose-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-lg font-bold text-slate-900">
            {metrics.missing_sources_projects_count} No-Source
          </div>
          <div className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-slate-500">
            <ShieldAlert className="h-3 w-3 text-amber-600" aria-hidden="true" />
            {metrics.projects_with_incomplete_evidence} incomplete metadata
          </div>
        </div>
      </div>

      {metrics.recent_errors && metrics.recent_errors.length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-xs">
          <div className="flex items-center gap-1.5 font-semibold text-rose-900">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Recent Failed / Partial Run Errors ({metrics.recent_errors.length})</span>
          </div>
          <ul className="mt-1.5 space-y-1 text-[11px] text-rose-900">
            {metrics.recent_errors.slice(0, 5).map((err) => (
              <li key={err.run_id} className="truncate">
                <span className="font-semibold">
                  Run #{err.run_id} ({err.error_category}):
                </span>{" "}
                {err.error_message}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};
