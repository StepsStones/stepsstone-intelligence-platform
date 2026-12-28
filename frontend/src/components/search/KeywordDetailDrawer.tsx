import React, { useMemo } from "react";
import { X } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { KeywordDetailResponse } from "../../types/searchIntelligence";
import { formatPeriodLabel, formatTimestamp } from "./keywordAnalyticsUtils";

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
  const monthlySeries = useMemo(() => {
    const rows = (detail?.recent_metrics || [])
      .filter((m) => m.search_period !== "rolling_12m" && m.average_monthly_searches !== null)
      .slice()
      .sort((a, b) => a.search_period.localeCompare(b.search_period));
    return rows.map((m) => ({
      period: m.search_period,
      label: formatPeriodLabel(m.search_period),
      searches: m.average_monthly_searches as number,
    }));
  }, [detail]);

  const stats = useMemo(() => {
    if (monthlySeries.length === 0) return null;
    const vals = monthlySeries.map((r) => r.searches);
    const avg = Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10;
    const latest = vals[vals.length - 1];
    const first = vals[0];
    const prev = vals.length >= 2 ? vals[vals.length - 2] : null;
    const high = Math.max(...vals);
    const low = Math.min(...vals);
    const obsGrowth = first > 0 ? Math.round(((latest - first) / first) * 1000) / 10 : null;
    const momGrowth = prev !== null && prev > 0 ? Math.round(((latest - prev) / prev) * 1000) / 10 : null;
    return { avg, latest, high, low, obsGrowth, momGrowth };
  }, [monthlySeries]);

  if (!detail && !loading) return null;

  const latestMetric = (detail?.recent_metrics || [])[0] || null;
  const googleAvg =
    (detail?.recent_metrics || []).find((m) => m.google_reported_avg_searches != null)
      ?.google_reported_avg_searches ?? null;
  const bidLow = latestMetric?.low_top_of_page_bid_micros;
  const bidHigh = latestMetric?.high_top_of_page_bid_micros;
  const currency = latestMetric?.currency_code || "INR";

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#242424]/35 backdrop-blur-[2px]"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-2xl flex-col border-l border-lux-border bg-lux-ivory shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between border-b border-lux-border bg-white px-6 py-4">
          <div className="pr-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-lux-gold">
              {detail?.category || "Keyword Intelligence"}
            </p>
            <h2 className="mt-1 font-serif text-xl font-bold text-lux-coffee">
              {loading ? "Loading keyword details..." : detail?.keyword}
            </h2>
            {detail && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-lux-muted">
                <span>{detail.location_name || "Chennai (City-Wide)"}</span>
                <span>·</span>
                <span>Source: Google Ads</span>
                {latestMetric?.collected_at && (
                  <>
                    <span>·</span>
                    <span>Updated {formatTimestamp(latestMetric.collected_at)}</span>
                  </>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close detail drawer"
            className="rounded-lg border border-lux-border p-1.5 text-lux-coffee hover:bg-lux-ivory"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {loading || !detail ? (
            <div className="py-12 text-center text-sm text-lux-muted">
              Loading 12-month search history...
            </div>
          ) : (
            <>
              {/* Key Stats Grid */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-lux-border bg-white p-3.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-lux-muted">
                    Calculated Avg / Mo
                  </div>
                  <div className="mt-1 text-xl font-bold tabular-nums text-lux-coffee">
                    {stats ? stats.avg.toLocaleString() : "Unavailable"}
                  </div>
                  <div className="text-[10px] text-lux-muted">
                    Google Avg: {googleAvg !== null ? googleAvg.toLocaleString() : "—"}
                  </div>
                </div>

                <div className="rounded-xl border border-lux-border bg-white p-3.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-lux-muted">
                    Latest Month
                  </div>
                  <div className="mt-1 text-xl font-bold tabular-nums text-lux-coffee">
                    {stats ? stats.latest.toLocaleString() : "Unavailable"}
                  </div>
                  <div className="text-[10px] text-lux-muted">
                    {stats?.momGrowth !== null && stats?.momGrowth !== undefined
                      ? `MoM: ${stats.momGrowth > 0 ? "+" : ""}${stats.momGrowth}%`
                      : "MoM unavailable"}
                  </div>
                </div>

                <div className="rounded-xl border border-lux-border bg-white p-3.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-lux-muted">
                    Observed Growth
                  </div>
                  <div
                    className={`mt-1 text-xl font-bold tabular-nums ${
                      stats?.obsGrowth === null || stats?.obsGrowth === undefined
                        ? "text-lux-muted"
                        : stats.obsGrowth > 0
                        ? "text-lux-pos"
                        : stats.obsGrowth < 0
                        ? "text-lux-neg"
                        : "text-lux-coffee"
                    }`}
                  >
                    {stats?.obsGrowth !== null && stats?.obsGrowth !== undefined
                      ? `${stats.obsGrowth > 0 ? "+" : ""}${stats.obsGrowth}%`
                      : "—"}
                  </div>
                  <div className="text-[10px] text-lux-muted">
                    Range: {stats ? `${stats.low.toLocaleString()} – ${stats.high.toLocaleString()}` : "—"}
                  </div>
                </div>
              </div>

              {/* Interactive 12-Month Line Chart */}
              <div className="rounded-2xl border border-lux-border bg-white p-4 shadow-sm">
                <div className="mb-3">
                  <h3 className="font-serif text-sm font-bold text-lux-coffee">
                    12-Month Search Interest Trend
                  </h3>
                  <p className="text-[11px] text-lux-muted">
                    Monthly search volume estimates reported by Google Ads Keyword Planner
                  </p>
                </div>
                {monthlySeries.length > 0 ? (
                  <div className="h-56 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={monthlySeries} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                        <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" />
                        <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                        <YAxis tick={{ fontSize: 10, fill: "#64748B" }} width={42} />
                        <Tooltip
                          contentStyle={{
                            borderRadius: "10px",
                            borderColor: "#E7E2D9",
                            fontSize: "12px",
                          }}
                        />
                        <Line
                          type="monotone"
                          dataKey="searches"
                          name="Monthly Searches"
                          stroke="#493629"
                          strokeWidth={2.5}
                          dot={{ r: 3.5, fill: "#B69A65", stroke: "#493629", strokeWidth: 1.5 }}
                          activeDot={{ r: 6, fill: "#B69A65" }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <div className="rounded-xl bg-lux-ivory px-4 py-8 text-center text-xs text-lux-muted">
                    Google Ads did not return monthly search volume history for this keyword.
                  </div>
                )}
              </div>

              {/* Advertising Context */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-lux-border bg-white p-4 text-xs">
                  <div className="font-semibold text-lux-coffee">Google Ads Advertising Competition</div>
                  <p className="mt-1 text-sm font-bold text-lux-ink">
                    {latestMetric?.competition_level || "Not Reported"}
                    {latestMetric?.competition_index != null ? ` (${latestMetric.competition_index}/100)` : ""}
                  </p>
                  <p className="mt-1 text-[10px] text-lux-muted">
                    Reflects paid ad bidding competition — not organic SEO difficulty.
                  </p>
                </div>

                <div className="rounded-xl border border-lux-border bg-white p-4 text-xs">
                  <div className="font-semibold text-lux-coffee">Top-of-Page Bid Estimate</div>
                  <p className="mt-1 text-sm font-bold tabular-nums text-lux-ink">
                    {bidLow != null || bidHigh != null
                      ? `${bidLow != null ? (bidLow / 1_000_000).toFixed(2) : "—"} – ${
                          bidHigh != null ? (bidHigh / 1_000_000).toFixed(2) : "—"
                        } ${currency}`
                      : "Not Reported"}
                  </p>
                  <p className="mt-1 text-[10px] text-lux-muted">
                    Current snapshot estimate, not historical monthly bid cost.
                  </p>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
