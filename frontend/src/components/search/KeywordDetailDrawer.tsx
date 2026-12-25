import React from "react";
import { BarChart3, TrendingUp, X } from "lucide-react";
import type { KeywordDetailResponse } from "../../types/searchIntelligence";
import { SourceTypeBadge, TrendDirectionBadge } from "./SearchOverviewCards";

interface KeywordDetailDrawerProps {
  detail: KeywordDetailResponse | null;
  loading: boolean;
  onClose: () => void;
}

export const KeywordDetailDrawer: React.FC<KeywordDetailDrawerProps> = ({
  detail,
  loading,
  onClose,
}) => {
  if (!detail && !loading) return null;

  const volumeSeries = (detail?.recent_metrics || [])
    .filter((m) => m.average_monthly_searches !== null)
    .slice()
    .reverse();

  const trendSeries = (detail?.recent_metrics || [])
    .filter((m) => m.trend_interest !== null)
    .slice()
    .reverse();

  const maxVol = Math.max(1, ...volumeSeries.map((m) => m.average_monthly_searches || 0));

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-3xl flex-col bg-white shadow-2xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="pr-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-brand-600">
              {detail?.category || "Keyword Intelligence"}
            </p>
            <h2 className="mt-1 text-lg font-bold text-slate-900">
              {loading ? "Loading keyword metrics..." : detail?.keyword}
            </h2>
            {detail && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                <span
                  className={`rounded-full border px-2.5 py-0.5 font-medium ${
                    detail.is_active
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                      : "border-slate-200 bg-slate-100 text-slate-600"
                  }`}
                >
                  {detail.is_active ? "Active" : "Paused"}
                </span>
                {detail.location_name && (
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700">
                    Corridor: {detail.location_name}
                  </span>
                )}
                <TrendDirectionBadge direction={detail.latest_trend_direction} />
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {loading || !detail ? (
            <div className="py-12 text-center text-sm text-slate-500">
              Loading historical metrics and trend analyses...
            </div>
          ) : (
            <>
              {detail.description && (
                <p className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
                  {detail.description}
                </p>
              )}

              {/* Separate Charts: Never combine Ads volume and Trends 0-100 on one scale */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="mb-3 flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-brand-600" />
                    <h3 className="text-xs font-semibold text-slate-900">
                      Monthly Search Volume (Absolute)
                    </h3>
                  </div>
                  {volumeSeries.length > 0 ? (
                    <div className="space-y-2">
                      {volumeSeries.map((m) => {
                        const pct = Math.round(
                          ((m.average_monthly_searches || 0) / maxVol) * 100
                        );
                        return (
                          <div key={m.id} className="text-xs">
                            <div className="mb-0.5 flex justify-between text-[11px]">
                              <span className="text-slate-600">
                                {m.search_period} ({m.location_name})
                              </span>
                              <span className="font-semibold text-slate-900">
                                {m.average_monthly_searches?.toLocaleString()}
                              </span>
                            </div>
                            <div className="h-2 w-full rounded-full bg-slate-100">
                              <div
                                className="h-full rounded-full bg-brand-600"
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">
                      No absolute monthly search volume recorded yet.
                    </p>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="mb-3 flex items-center gap-2">
                    <TrendingUp className="h-4 w-4 text-amber-600" />
                    <h3 className="text-xs font-semibold text-slate-900">
                      Google Trends Relative Interest (0–100 Scale)
                    </h3>
                  </div>
                  {trendSeries.length > 0 ? (
                    <div className="space-y-2">
                      {trendSeries.map((m) => {
                        const val = Number(m.trend_interest || 0);
                        return (
                          <div key={m.id} className="text-xs">
                            <div className="mb-0.5 flex justify-between text-[11px]">
                              <span className="text-slate-600">
                                {m.search_period} ({m.location_name})
                              </span>
                              <span className="font-semibold text-amber-800">{val} / 100</span>
                            </div>
                            <div className="h-2 w-full rounded-full bg-slate-100">
                              <div
                                className="h-full rounded-full bg-amber-500"
                                style={{ width: `${Math.min(100, val)}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">
                      No relative Trends interest points recorded yet.
                    </p>
                  )}
                </div>
              </div>

              {/* AI Trend Analyses */}
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  AI Demand & Opportunity Analyses ({detail.trend_analyses.length})
                </h3>
                {detail.trend_analyses.length > 0 ? (
                  <div className="mt-2 space-y-2.5">
                    {detail.trend_analyses.map((a) => (
                      <div
                        key={a.id}
                        className="rounded-lg border border-brand-100 bg-brand-50/40 p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-900">
                              {a.location_name || "All Corridors"} ({a.analysis_period})
                            </span>
                            <TrendDirectionBadge direction={a.trend_direction} />
                          </div>
                          <span className="font-medium text-slate-700">
                            Opportunity:{" "}
                            {a.opportunity_score !== null ? `${a.opportunity_score}/100` : "Insufficient Data"}
                            {" • "}
                            Confidence:{" "}
                            {a.confidence_score !== null
                              ? `${Math.round(Number(a.confidence_score) * 100)}%`
                              : "N/A"}
                          </span>
                        </div>
                        <p className="mt-1.5 text-slate-700">{a.demand_summary}</p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1.5 text-xs text-slate-500">
                    No AI trend analysis generated for this keyword yet.
                  </p>
                )}
              </div>

              {/* Raw Historical Metric Records */}
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Collected Metric History ({detail.recent_metrics.length})
                </h3>
                {detail.recent_metrics.length > 0 ? (
                  <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
                    <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                      <thead className="bg-slate-50 text-slate-500">
                        <tr>
                          <th className="px-3 py-2 font-medium">Period</th>
                          <th className="px-3 py-2 font-medium">Location</th>
                          <th className="px-3 py-2 font-medium">Avg Searches</th>
                          <th className="px-3 py-2 font-medium">Competition</th>
                          <th className="px-3 py-2 font-medium">Top Bid Est.</th>
                          <th className="px-3 py-2 font-medium">Trends (0–100)</th>
                          <th className="px-3 py-2 font-medium">Source & Provenance</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 bg-white">
                        {detail.recent_metrics.map((m) => (
                          <tr key={m.id}>
                            <td className="whitespace-nowrap px-3 py-2 font-medium text-slate-900">
                              {m.search_period}
                            </td>
                            <td className="px-3 py-2 text-slate-700">{m.location_name}</td>
                            <td className="px-3 py-2 text-slate-800">
                              {m.average_monthly_searches !== null
                                ? m.average_monthly_searches.toLocaleString()
                                : "Unavailable"}
                            </td>
                            <td className="px-3 py-2 text-slate-700">
                              {m.competition_level || "Unavailable"}
                              {m.competition_index !== null ? ` (${m.competition_index})` : ""}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2 text-slate-700 tabular-nums">
                              {m.low_top_of_page_bid_micros !== null ||
                              m.high_top_of_page_bid_micros !== null
                                ? `${
                                    m.low_top_of_page_bid_micros !== null
                                      ? `₹${(m.low_top_of_page_bid_micros / 1_000_000).toFixed(2)}`
                                      : "—"
                                  } – ${
                                    m.high_top_of_page_bid_micros !== null
                                      ? `₹${(m.high_top_of_page_bid_micros / 1_000_000).toFixed(2)}`
                                      : "—"
                                  }`
                                : "Unavailable"}
                            </td>
                            <td className="px-3 py-2 text-slate-800">
                              {m.trend_interest !== null ? `${m.trend_interest}/100` : "Unavailable"}
                            </td>
                            <td className="px-3 py-2">
                              <SourceTypeBadge sourceType={m.source_type} />
                              <div className="mt-0.5 text-[11px] text-slate-500">{m.provenance}</div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="mt-1.5 text-xs text-slate-500">
                    No historical metrics stored for this keyword yet.
                  </p>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
