import React from "react";
import { AlertTriangle, CheckCircle2, FileText, ShieldCheck, Sparkles } from "lucide-react";
import type { SearchReportRead } from "../../types/searchIntelligence";

interface AiReportsPanelProps {
  latestReport: SearchReportRead | null;
  reports: SearchReportRead[];
  selectedReport: SearchReportRead | null;
  loading: boolean;
  onSelectReport: (reportId: number) => void;
}

export const AiReportsPanel: React.FC<AiReportsPanelProps> = ({
  latestReport,
  reports,
  selectedReport,
  loading,
  onSelectReport,
}) => {
  const active = selectedReport || latestReport;

  if (loading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        Loading search intelligence AI reports...
      </div>
    );
  }

  if (!active) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center">
        <FileText className="mx-auto h-8 w-8 text-slate-400" />
        <h3 className="mt-2 text-sm font-semibold text-slate-900">
          No Search Intelligence Reports Generated Yet
        </h3>
        <p className="mt-1 text-xs text-slate-500">
          Live Google Ads and Google Trends data collection must be connected and executed before an
          intelligence report can be generated.
        </p>
      </div>
    );
  }

  const kf = active.key_findings || {};
  const isInsufficient = kf.status === "insufficient_data";

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      {/* Report Detail */}
      <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-6 shadow-sm lg:col-span-2">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-brand-600" />
              <span className="text-xs font-semibold uppercase tracking-wide text-brand-600">
                GPT-6.2 Astra Search Intelligence Report
              </span>
            </div>
            <h2 className="mt-1 text-lg font-bold text-slate-900">{active.report_title}</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Period: {active.report_period} • Model:{" "}
              <span className="font-mono">{active.analysis_model || "N/A"}</span> • Generated:{" "}
              {new Date(active.generated_at).toLocaleString()}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${
                isInsufficient
                  ? "border-amber-200 bg-amber-50 text-amber-800"
                  : "border-emerald-200 bg-emerald-50 text-emerald-700"
              }`}
            >
              {isInsufficient ? "Insufficient Data" : "Completed"}
            </span>
            <span className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700">
              Confidence:{" "}
              {active.confidence_score !== null
                ? `${Math.round(Number(active.confidence_score) * 100)}%`
                : "N/A"}
            </span>
          </div>
        </div>

        {/* Executive Summary */}
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Executive Summary
          </h3>
          <p className="mt-1.5 text-sm leading-relaxed text-slate-800">
            {active.executive_summary}
          </p>
        </div>

        {kf.data_coverage_note && (
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
            <span className="font-semibold text-slate-900">Data Coverage: </span>
            {kf.data_coverage_note}
          </div>
        )}

        {/* Clearly Distinguished Observed Metrics vs AI Interpretation */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/30 p-4 text-xs">
            <div className="mb-2 flex items-center gap-1.5 font-semibold text-emerald-900">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              Observed Database Metrics
            </div>
            <ul className="space-y-1 text-slate-700">
              <li>
                Total metric records analyzed:{" "}
                <span className="font-semibold">{kf.total_metrics ?? 0}</span>
              </li>
              <li>
                Source types:{" "}
                <span className="font-semibold">
                  {(kf.source_types_present || []).join(", ") || "None"}
                </span>
              </li>
              {(kf.high_demand_keywords || []).length > 0 && (
                <li>
                  High-demand keywords:{" "}
                  <span className="font-semibold">
                    {(kf.high_demand_keywords || []).join(", ")}
                  </span>
                </li>
              )}
              {(kf.high_interest_locations || []).length > 0 && (
                <li>
                  High-interest corridors:{" "}
                  <span className="font-semibold">
                    {(kf.high_interest_locations || []).join(", ")}
                  </span>
                </li>
              )}
              {(kf.growing_search_categories || []).length > 0 && (
                <li>
                  Growing categories:{" "}
                  <span className="font-semibold">
                    {(kf.growing_search_categories || []).join(", ")}
                  </span>
                </li>
              )}
            </ul>
          </div>

          <div className="rounded-xl border border-brand-200 bg-brand-50/30 p-4 text-xs">
            <div className="mb-2 flex items-center gap-1.5 font-semibold text-brand-900">
              <Sparkles className="h-4 w-4 text-brand-600" />
              AI Strategic Interpretation & Next Steps
            </div>
            {(kf.emerging_opportunities || []).length > 0 && (
              <div className="mb-2">
                <div className="font-semibold text-slate-800">Emerging Opportunities:</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {(kf.emerging_opportunities || []).map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
            {(active.recommendations || []).length > 0 && (
              <div>
                <div className="font-semibold text-slate-800">Recommended Next Steps:</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {(active.recommendations || []).map((rec, idx) => (
                    <li key={idx}>{rec}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>

        {/* Location Comparison Breakdown from Report */}
        {(kf.location_comparison || []).length > 0 && (
          <div>
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Corridor Findings (Observed vs. AI Assessment)
            </h3>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {(kf.location_comparison || []).map((loc, idx) => (
                <div
                  key={idx}
                  className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-900">{loc.location_name}</span>
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                        loc.has_sufficient_data
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {loc.has_sufficient_data ? "Sufficient Data" : "Insufficient Data"}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-600">
                    <span className="font-medium text-slate-800">Observed:</span>{" "}
                    {loc.observed_summary}
                  </p>
                  <p className="mt-1 text-slate-600">
                    <span className="font-medium text-slate-800">Interpretation:</span>{" "}
                    {loc.ai_interpretation}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Risks & Limitations */}
        {(kf.risks_and_limitations || []).length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-4 text-xs">
            <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-amber-900">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              Risks & Limitations
            </div>
            <ul className="list-disc space-y-1 pl-4 text-amber-900/90">
              {(kf.risks_and_limitations || []).map((r, idx) => (
                <li key={idx}>{r}</li>
              ))}
            </ul>
          </div>
        )}

        {kf.disclaimer && (
          <p className="border-t border-slate-100 pt-3 text-[11px] text-slate-500">
            {kf.disclaimer}
          </p>
        )}
      </div>

      {/* Report History Sidebar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <h3 className="mb-3 text-sm font-semibold text-slate-900">
          Generated Report History ({reports.length})
        </h3>
        <div className="space-y-2">
          {reports.map((rep) => {
            const selected = rep.id === active.id;
            return (
              <button
                key={rep.id}
                type="button"
                onClick={() => onSelectReport(rep.id)}
                className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                  selected
                    ? "border-brand-500 bg-brand-50/60"
                    : "border-slate-200 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-slate-900">{rep.report_period}</span>
                  {selected && <CheckCircle2 className="h-3.5 w-3.5 text-brand-600" />}
                </div>
                <div className="mt-0.5 truncate text-slate-700">{rep.report_title}</div>
                <div className="mt-1 text-[11px] text-slate-500">
                  {new Date(rep.generated_at).toLocaleString()}
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
};
