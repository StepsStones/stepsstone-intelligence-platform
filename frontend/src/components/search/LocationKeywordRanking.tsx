import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Award, Search, TrendingDown, TrendingUp } from "lucide-react";

export interface RankedKeywordRow {
  rank?: number;
  keyword_id: number;
  keyword: string;
  category: string;
  keyword_type: string;
  location_name?: string;
  avg_monthly_searches: number | null;
  google_reported_avg_searches: number | null;
  latest_month_searches: number | null;
  latest_period: string | null;
  growth_pct: number | null;
  mom_growth_pct: number | null;
  trend: string;
  competition_level: string | null;
  is_low_volume_volatile?: boolean;
  sparkline?: number[];
}

interface LocationKeywordRankingProps {
  title?: string;
  locationName: string;
  rankedKeywords: RankedKeywordRow[];
  unavailableKeywords: RankedKeywordRow[];
  categoriesAvailable: string[];
  showLocationBadge?: boolean;
  onSelectKeyword: (keywordId: number) => void;
}

type SortKey = "avg_monthly_searches" | "latest_month_searches" | "growth_pct" | "keyword";

const Sparkline: React.FC<{ values?: number[]; trend: string }> = ({ values, trend }) => {
  if (!values || values.length < 2) {
    return <span className="text-[10px] text-slate-300">—</span>;
  }
  const w = 58;
  const h = 18;
  const pad = 2;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const pts = values
    .map((v, i) => {
      const x = pad + (i / (values.length - 1)) * (w - pad * 2);
      const y = h - pad - ((v - min) / range) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const stroke =
    trend === "rising" ? "#15803d" : trend === "declining" ? "#dc2626" : "#64748b";
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="inline-block overflow-visible">
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
      />
    </svg>
  );
};

export const LocationKeywordRanking: React.FC<LocationKeywordRankingProps> = ({
  title,
  locationName,
  rankedKeywords,
  unavailableKeywords,
  categoriesAvailable,
  showLocationBadge = false,
  onSelectKeyword,
}) => {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("avg_monthly_searches");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [showAll, setShowAll] = useState(false);

  const toggleSort = (key: SortKey) => {
    if (sortBy === key) {
      setSortOrder((o) => (o === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(key);
      setSortOrder(key === "keyword" ? "asc" : "desc");
    }
  };

  const filteredRanked = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = rankedKeywords.filter((r) => {
      if (category && r.category !== category) return false;
      if (q && !r.keyword.toLowerCase().includes(q)) return false;
      return true;
    });
    const dir = sortOrder === "desc" ? -1 : 1;
    return list.slice().sort((a, b) => {
      if (sortBy === "keyword") return a.keyword.localeCompare(b.keyword) * dir;
      const av = (a[sortBy] ?? -999999) as number;
      const bv = (b[sortBy] ?? -999999) as number;
      return (av - bv) * dir;
    });
  }, [rankedKeywords, search, category, sortBy, sortOrder]);

  const displayed = showAll ? filteredRanked : filteredRanked.slice(0, 5);

  const renderSortIcon = (key: SortKey) => {
    if (sortBy !== key) return null;
    return sortOrder === "desc" ? (
      <ArrowDown className="inline h-3 w-3 text-[#B69A65]" />
    ) : (
      <ArrowUp className="inline h-3 w-3 text-[#B69A65]" />
    );
  };

  const compBadge = (level: string | null) => {
    if (!level) return <span className="text-[10px] text-slate-400">—</span>;
    const upper = level.toUpperCase();
    const cls =
      upper === "HIGH"
        ? "bg-rose-50 text-rose-700"
        : upper === "MEDIUM"
        ? "bg-amber-50 text-amber-700"
        : "bg-emerald-50 text-emerald-700";
    return (
      <span className={`rounded-full px-1.5 py-0.5 text-[9.5px] font-semibold ${cls}`}>
        {upper.charAt(0) + upper.slice(1).toLowerCase()}
      </span>
    );
  };

  return (
    <div className="rounded-2xl border border-lux-border bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-lux-border px-4 py-3">
        <div>
          <h3 className="text-sm font-bold text-[#242424]">
            {title || `Top Property Keywords in ${locationName}`}
          </h3>
          <p className="text-[11px] text-slate-500">
            Ranked by average monthly searches · Click any row for 12-month history
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter keywords..."
              className="h-7 w-32 rounded-lg border border-lux-border bg-lux-ivory/50 pl-7 pr-2 text-xs text-[#242424] focus:border-[#B69A65] focus:bg-white focus:outline-none sm:w-36"
            />
          </div>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            aria-label="Filter keywords by property category"
            className="h-7 rounded-lg border border-lux-border bg-white px-2 text-xs text-[#242424] focus:border-[#B69A65] focus:outline-none"
          >
            <option value="">All Categories</option>
            {categoriesAvailable.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-lux-border text-left text-xs">
          <thead className="bg-lux-ivory text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="cursor-pointer px-2.5 py-2" onClick={() => toggleSort("keyword")}>
                Keyword {renderSortIcon("keyword")}
              </th>
              <th className="px-2.5 py-2">Category</th>
              <th
                className="cursor-pointer px-2.5 py-2 text-right"
                onClick={() => toggleSort("avg_monthly_searches")}
              >
                Avg/Mo {renderSortIcon("avg_monthly_searches")}
              </th>
              <th
                className="cursor-pointer px-2.5 py-2 text-right"
                onClick={() => toggleSort("latest_month_searches")}
              >
                Latest {renderSortIcon("latest_month_searches")}
              </th>
              <th
                className="cursor-pointer px-2.5 py-2 text-right"
                onClick={() => toggleSort("growth_pct")}
              >
                Growth {renderSortIcon("growth_pct")}
              </th>
              <th className="px-2.5 py-2 text-center">12m</th>
              <th className="px-3 py-2 text-center">Ads Comp.</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-lux-border/60 bg-white">
            {displayed.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-6 text-center text-slate-500">
                  No ranked keywords with monthly search volume match your filters.
                </td>
              </tr>
            ) : (
              displayed.map((row, i) => {
                const isTop =
                  i === 0 &&
                  sortBy === "avg_monthly_searches" &&
                  sortOrder === "desc" &&
                  !search &&
                  !category;
                return (
                  <tr
                    key={`${row.location_name ?? ""}-${row.keyword_id}`}
                    onClick={() => onSelectKeyword(row.keyword_id)}
                    className={`cursor-pointer transition hover:bg-lux-ivory/70 ${
                      isTop ? "bg-[#B69A65]/10" : ""
                    }`}
                  >
                    <td className="px-3 py-2 font-semibold text-[#174B37] tabular-nums">
                      {isTop ? (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-[#B69A65] px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                          <Award className="h-2.5 w-2.5" /> 1
                        </span>
                      ) : (
                        `${i + 1}`
                      )}
                    </td>
                    <td className="px-2.5 py-2 font-semibold text-[#242424]">
                      <div className="flex flex-wrap items-center gap-1">
                        <span>{row.keyword}</span>
                        {showLocationBadge && row.location_name && (
                          <span className="rounded bg-[#174B37]/10 px-1.5 py-0.5 text-[9px] font-semibold text-[#174B37]">
                            {row.location_name}
                          </span>
                        )}
                        {row.keyword_type === "competitor_branded" && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[9px] font-medium text-slate-500">
                            Competitor
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-2.5 py-2 text-[11px] text-slate-500">{row.category}</td>
                    <td className="px-2.5 py-2 text-right font-bold tabular-nums text-[#174B37]">
                      {row.avg_monthly_searches !== null
                        ? Math.round(row.avg_monthly_searches).toLocaleString()
                        : "—"}
                    </td>
                    <td className="px-2.5 py-2 text-right tabular-nums text-[#242424]">
                      {row.latest_month_searches !== null
                        ? row.latest_month_searches.toLocaleString()
                        : "—"}
                    </td>
                    <td
                      className={`px-2.5 py-2 text-right font-semibold tabular-nums ${
                        row.growth_pct === null
                          ? "text-slate-400"
                          : row.growth_pct > 0
                          ? "text-emerald-700"
                          : row.growth_pct < 0
                          ? "text-rose-600"
                          : "text-slate-500"
                      }`}
                    >
                      {row.growth_pct === null ? (
                        "—"
                      ) : (
                        <span className="inline-flex items-center gap-0.5">
                          {row.growth_pct > 0 ? (
                            <TrendingUp className="h-2.5 w-2.5" />
                          ) : row.growth_pct < 0 ? (
                            <TrendingDown className="h-2.5 w-2.5" />
                          ) : null}
                          {row.growth_pct > 0 ? "+" : ""}
                          {row.growth_pct}%
                        </span>
                      )}
                    </td>
                    <td className="px-2.5 py-2 text-center">
                      <Sparkline values={row.sparkline} trend={row.trend} />
                    </td>
                    <td className="px-3 py-2 text-center">{compBadge(row.competition_level)}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {filteredRanked.length > 5 && (
        <div className="border-t border-lux-border px-4 py-2 text-center">
          <button
            type="button"
            onClick={() => setShowAll((v) => !v)}
            className="text-xs font-semibold text-[#174B37] hover:text-[#B69A65]"
          >
            {showAll ? "Show Top 5 Keywords" : `View All ${filteredRanked.length} Keywords`}
          </button>
        </div>
      )}

      {unavailableKeywords.length > 0 && (
        <div className="border-t border-lux-border bg-lux-ivory/50 px-4 py-2 text-[10.5px] text-slate-500">
          <span className="font-semibold text-[#242424]">
            Volume Not Reported by Google ({unavailableKeywords.length}):
          </span>{" "}
          {unavailableKeywords.map((u) => u.keyword).join(" · ")}
        </div>
      )}
    </div>
  );
};
