import React, { useMemo, useState } from "react";
import { TrendingUp } from "lucide-react";
import type { KeywordMetricRead } from "../../types/searchIntelligence";
import { NA_LABEL, formatPeriodLabel } from "./keywordAnalyticsUtils";

export interface ServerMonthlyTrendPoint {
  search_period: string;
  avg_monthly_searches: number | null;
  total_monthly_searches: number;
  keyword_count: number;
}

interface PropertySearchTrendsChartProps {
  metrics: KeywordMetricRead[];
  serverTrends?: ServerMonthlyTrendPoint[];
  loading: boolean;
}

interface MonthlyChartPoint {
  period: string;
  label: string;
  avgVolume: number | null;
  avgInterest: number | null;
  keywordCount?: number;
}

export const PropertySearchTrendsChart: React.FC<PropertySearchTrendsChartProps> = ({
  metrics,
  serverTrends,
  loading,
}) => {
  const [selectedPeriod, setSelectedPeriod] = useState<string>("");

  const usingServerTrends = Boolean(serverTrends && serverTrends.length > 0);

  const availablePeriods = useMemo(() => {
    if (usingServerTrends && serverTrends) {
      return serverTrends.map((t) => t.search_period).sort();
    }
    return Array.from(new Set(metrics.map((m) => m.search_period))).sort();
  }, [usingServerTrends, serverTrends, metrics]);

  const series: MonthlyChartPoint[] = useMemo(() => {
    if (usingServerTrends && serverTrends) {
      const filtered = selectedPeriod
        ? serverTrends.filter((t) => t.search_period === selectedPeriod)
        : serverTrends;
      return filtered
        .slice()
        .sort((a, b) => a.search_period.localeCompare(b.search_period))
        .map((t) => ({
          period: t.search_period,
          label: formatPeriodLabel(t.search_period),
          avgVolume: t.avg_monthly_searches !== null ? Math.round(t.avg_monthly_searches) : null,
          avgInterest: null,
          keywordCount: t.keyword_count,
        }));
    }

    const filtered = selectedPeriod
      ? metrics.filter((m) => m.search_period === selectedPeriod)
      : metrics;

    const bucket = new Map<
      string,
      { volSum: number; volCount: number; intSum: number; intCount: number }
    >();

    for (const m of filtered) {
      const cur = bucket.get(m.search_period) || {
        volSum: 0,
        volCount: 0,
        intSum: 0,
        intCount: 0,
      };
      if (m.average_monthly_searches !== null) {
        cur.volSum += m.average_monthly_searches;
        cur.volCount += 1;
      }
      if (m.trend_interest !== null) {
        cur.intSum += Number(m.trend_interest);
        cur.intCount += 1;
      }
      bucket.set(m.search_period, cur);
    }

    return Array.from(bucket.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([period, stats]) => ({
        period,
        label: formatPeriodLabel(period),
        avgVolume: stats.volCount > 0 ? Math.round(stats.volSum / stats.volCount) : null,
        avgInterest:
          stats.intCount > 0 ? Math.round((stats.intSum / stats.intCount) * 10) / 10 : null,
      }));
  }, [usingServerTrends, serverTrends, metrics, selectedPeriod]);

  const hasAnyTrendsData = useMemo(
    () => series.some((pt) => pt.avgInterest !== null),
    [series]
  );

  if (loading) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-500 shadow-sm">
        Loading property search trends...
      </section>
    );
  }

  if (series.length === 0) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
          <TrendingUp className="h-4 w-4 text-slate-500" />
          <h2 className="text-sm font-bold text-slate-900">Property Search Trends</h2>
        </div>
        <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-8 text-center text-xs font-medium text-slate-600">
          No live search data available.
        </div>
      </section>
    );
  }

  // Dual-axis SVG geometry (rendered ONLY when real live metrics exist)
  const W = 680;
  const H = 225;
  const padL = 54;
  const padR = hasAnyTrendsData ? 48 : 20;
  const padT = 24;
  const padB = 38;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const maxVol = Math.max(1, ...series.map((p) => p.avgVolume ?? 0));
  const volCeil = Math.ceil(maxVol / 100) * 100 || 500;

  const pointsCount = series.length;
  const slotW = pointsCount > 0 ? plotW / pointsCount : plotW;
  const barW = Math.min(44, Math.max(16, slotW * 0.56));
  const labelStride = pointsCount > 9 ? 2 : 1;

  const xCenter = (idx: number) => padL + slotW * idx + slotW / 2;
  const yForInterest = (val: number) =>
    padT + plotH - (Math.min(100, Math.max(0, val)) / 100) * plotH;

  const interestPoints = series
    .map((p, idx) =>
      p.avgInterest !== null
        ? { x: xCenter(idx), y: yForInterest(p.avgInterest), val: p.avgInterest }
        : null
    )
    .filter((pt): pt is { x: number; y: number; val: number } => pt !== null);

  const linePath =
    interestPoints.length >= 2
      ? interestPoints
          .map((pt, idx) => `${idx === 0 ? "M" : "L"} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`)
          .join(" ")
      : "";

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-col justify-between gap-3 border-b border-slate-100 pb-3.5 sm:flex-row sm:items-center">
        <div className="flex items-start gap-2.5">
          <TrendingUp className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
          <div>
            <h2 className="text-sm font-bold text-slate-900">Property Search Trends</h2>
            <p className="text-xs text-slate-500">
              Live monthly average search volume compared alongside relative search interest (0–100).
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap items-center gap-3 text-[11px] font-medium text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-brand-600" />
              Avg Monthly Searches
            </span>
            {hasAnyTrendsData && (
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-ss-accent" />
                Relative Interest (0–100)
              </span>
            )}
          </div>

          <select
            aria-label="Filter trend chart by month"
            value={selectedPeriod}
            onChange={(e) => setSelectedPeriod(e.target.value)}
            className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-800 focus:border-brand-500 focus:outline-none"
          >
            <option value="">All Available Months ({availablePeriods.length})</option>
            {availablePeriods.map((p) => (
              <option key={p} value={p}>
                {formatPeriodLabel(p)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="h-56 w-full min-w-[440px]"
          role="img"
          aria-label="Combined monthly property search volume and relative search interest chart"
        >
          {[0, 0.5, 1].map((ratio) => {
            const y = padT + plotH - ratio * plotH;
            const volTick = Math.round(volCeil * ratio);
            const intTick = Math.round(100 * ratio);
            return (
              <g key={ratio}>
                <line
                  x1={padL}
                  y1={y}
                  x2={W - padR}
                  y2={y}
                  stroke="#e2e8f0"
                  strokeDasharray={ratio === 0 ? undefined : "3 3"}
                  strokeWidth="1"
                />
                <text x={padL - 8} y={y + 3} textAnchor="end" fontSize="10" fill="#64748b">
                  {volTick.toLocaleString()}
                </text>
                {hasAnyTrendsData && (
                  <text x={W - padR + 8} y={y + 3} textAnchor="start" fontSize="10" fill="#E88B32">
                    {intTick}
                  </text>
                )}
              </g>
            );
          })}

          <text x={padL - 8} y={12} textAnchor="end" fontSize="9.5" fontWeight="600" fill="#475569">
            Searches
          </text>
          {hasAnyTrendsData && (
            <text x={W - padR + 8} y={12} textAnchor="start" fontSize="9.5" fontWeight="600" fill="#E88B32">
              0–100
            </text>
          )}

          {series.map((pt, idx) => {
            const cx = xCenter(idx);
            const barH = pt.avgVolume !== null ? (pt.avgVolume / volCeil) * plotH : 0;
            const barY = padT + plotH - barH;
            const showLabel = idx % labelStride === 0 || idx === series.length - 1;
            return (
              <g key={pt.period}>
                {pt.avgVolume !== null && (
                  <>
                    <rect
                      x={cx - barW / 2}
                      y={barY}
                      width={barW}
                      height={Math.max(2, barH)}
                      rx="3"
                      fill="#174C36"
                      opacity="0.92"
                    />
                    {showLabel && (
                      <text
                        x={cx}
                        y={barY - 5}
                        textAnchor="middle"
                        fontSize="9.5"
                        fontWeight="600"
                        fill="#172B3A"
                      >
                        {pt.avgVolume.toLocaleString()}
                      </text>
                    )}
                  </>
                )}
                {showLabel && (
                  <text x={cx} y={H - 12} textAnchor="middle" fontSize="10" fontWeight="500" fill="#334155">
                    {pt.label}
                  </text>
                )}
              </g>
            );
          })}

          {hasAnyTrendsData && linePath && (
            <path
              d={linePath}
              fill="none"
              stroke="#E88B32"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          )}

          {interestPoints.map((pt, idx) => (
            <g key={idx}>
              <circle cx={pt.x} cy={pt.y} r="4.5" fill="#ffffff" stroke="#d97706" strokeWidth="2.5" />
              <text
                x={pt.x + 10}
                y={pt.y - 6}
                textAnchor="start"
                fontSize="10"
                fontWeight="700"
                fill="#92400e"
              >
                {pt.val}/100
              </text>
            </g>
          ))}
        </svg>

        <div className="mt-2 flex flex-wrap gap-3 border-t border-slate-100 pt-2.5 text-[11px] text-slate-600">
          {series.map((pt) => (
            <span key={pt.period} className="inline-flex items-center gap-1.5 rounded bg-slate-50 px-2.5 py-1">
              <strong className="text-slate-800">{pt.label}:</strong>
              <span>
                {pt.avgVolume !== null ? `${pt.avgVolume.toLocaleString()} avg searches` : NA_LABEL}
              </span>
              <span className="text-slate-300">·</span>
              <span className="font-medium text-amber-800">
                {pt.avgInterest !== null ? `${pt.avgInterest}/100 interest` : NA_LABEL}
              </span>
            </span>
          ))}
        </div>
      </div>
    </section>
  );
};
