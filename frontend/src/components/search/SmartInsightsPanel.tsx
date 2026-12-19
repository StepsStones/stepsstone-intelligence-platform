import React from "react";
import { ArrowUpRight, Lightbulb } from "lucide-react";
import type {
  SearchLocationSummaryRead,
  SearchReportRead,
} from "../../types/searchIntelligence";
import {
  type DatasetProvenanceSummary,
  type KeywordLocationPairInsight,
  INSUFFICIENT_LABEL,
  formatTimestamp,
} from "./keywordAnalyticsUtils";

interface SmartInsightsPanelProps {
  report: SearchReportRead | null;
  locations: SearchLocationSummaryRead[];
  pairInsights: KeywordLocationPairInsight[];
  provenance: DatasetProvenanceSummary;
  loading: boolean;
  onOpenAiReport: () => void;
}

export const SmartInsightsPanel: React.FC<SmartInsightsPanelProps> = ({
  report,
  locations,
  pairInsights,
  provenance,
  loading,
  onOpenAiReport,
}) => {
  if (loading) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-500 shadow-sm">
        Loading market insights...
      </section>
    );
  }

  // Strictly display placeholder when no live collected metrics or live report exist
  if (!provenance.hasAnyLiveMetrics || !report) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
          <Lightbulb className="h-4 w-4 text-slate-500" />
          <h2 className="text-sm font-bold text-slate-900">Market Insights</h2>
        </div>
        <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-8 text-center text-xs font-medium text-slate-600">
          Market insights will be available after live data collection.
        </div>
      </section>
    );
  }

  const risingPairs = pairInsights.filter((p) => p.trendDirection === "rising");
  const risingLocations = locations
    .filter((l) => l.trend_direction === "rising")
    .sort((a, b) => Number(b.opportunity_score || 0) - Number(a.opportunity_score || 0));
  const zeroDataLocations = locations.filter((l) => l.metric_record_count === 0);

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3.5">
        <div className="flex items-start gap-2.5">
          <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
          <div>
            <h2 className="text-sm font-bold text-slate-900">
              Market Insights &amp; Recommendations
            </h2>
            <p className="text-xs text-slate-500">
              Live search findings and evidence-backed recommendations ({formatTimestamp(report.generated_at)}).
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onOpenAiReport}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
        >
          <span>View Full AI Report</span>
          <ArrowUpRight className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="space-y-3 text-xs">
          <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3.5">
            <div className="font-semibold text-slate-900">Growing Property Search Keywords</div>
            {risingPairs.length > 0 ? (
              <ul className="mt-1.5 space-y-1 text-slate-700">
                {risingPairs.slice(0, 4).map((p) => (
                  <li key={p.key}>
                    <strong>{p.keyword}</strong> ({p.locationName})
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 text-slate-500">{INSUFFICIENT_LABEL}</p>
            )}
          </div>

          <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3.5">
            <div className="font-semibold text-slate-900">
              Locations with Growing Live Interest
            </div>
            <p className="mt-1 text-slate-700">
              {risingLocations.length > 0
                ? risingLocations.map((l) => l.location_name).join(", ")
                : INSUFFICIENT_LABEL}
            </p>
          </div>

          {zeroDataLocations.length > 0 && (
            <div className="rounded-lg border border-amber-200/80 bg-amber-50/40 p-3.5">
              <div className="font-semibold text-amber-950">Locations Requiring Data</div>
              <p className="mt-1 text-slate-700">
                {zeroDataLocations.map((l) => l.location_name).join(", ")}
              </p>
            </div>
          )}
        </div>

        <div className="space-y-3 text-xs">
          <p className="rounded-lg border border-slate-200 bg-slate-50/60 p-3.5 leading-relaxed text-slate-700">
            {report.executive_summary}
          </p>
          {(report.recommendations || []).length > 0 && (
            <ul className="list-disc space-y-1.5 pl-5 text-slate-700">
              {(report.recommendations || []).map((rec, i) => (
                <li key={i}>{rec}</li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
};
