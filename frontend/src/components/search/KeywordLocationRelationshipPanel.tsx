import React, { useMemo, useState } from "react";
import { GitMerge, RotateCcw, Search } from "lucide-react";
import type {
  KeywordRead,
  SearchLocationSummaryRead,
} from "../../types/searchIntelligence";
import {
  type KeywordLocationPairInsight,
  INSUFFICIENT_LABEL,
  NA_LABEL,
  NOT_CONNECTED_LABEL,
  formatPeriodLabel,
  getPropertyCategory,
} from "./keywordAnalyticsUtils";
import { SourceTypeBadge, TrendDirectionBadge } from "./SearchOverviewCards";

export const ALL_CORRIDORS_FILTER = "__all_corridors__";

interface KeywordLocationRelationshipPanelProps {
  keywords: KeywordRead[];
  pairs: KeywordLocationPairInsight[];
  locations: SearchLocationSummaryRead[];
  selectedLocationId: string;
  onLocationChange: (locationId: string) => void;
  loading: boolean;
  onSelectKeyword: (keywordId: number) => void;
}

export const KeywordLocationRelationshipPanel: React.FC<
  KeywordLocationRelationshipPanelProps
> = ({
  keywords,
  pairs,
  locations,
  selectedLocationId,
  onLocationChange,
  loading,
  onSelectKeyword,
}) => {
  const [localCategory, setLocalCategory] = useState("");
  const [localSearch, setLocalSearch] = useState("");

  // Build rows strictly from configured keywords merged with any collected live metrics
  const rows = useMemo(() => {
    const pairsByKw = new Map<number, KeywordLocationPairInsight[]>();
    for (const p of pairs) {
      const arr = pairsByKw.get(p.keywordId) || [];
      arr.push(p);
      pairsByKw.set(p.keywordId, arr);
    }

    const built: {
      rowKey: string;
      keywordId: number;
      keyword: string;
      propertyCategory: string;
      locationId: number | null;
      locationName: string;
      volume: number | null;
      volumeChangePct: number | null;
      earliestPeriod: string | null;
      latestPeriod: string | null;
      trendInterest: number | null;
      trendDirection: string;
      sourceType: string | null;
      isActive: boolean;
    }[] = [];

    for (const kw of keywords) {
      const kwPairs = pairsByKw.get(kw.id) || [];
      if (kwPairs.length > 0) {
        for (const p of kwPairs) {
          built.push({
            rowKey: p.key,
            keywordId: kw.id,
            keyword: kw.keyword,
            propertyCategory: p.propertyCategory,
            locationId: p.locationId,
            locationName: p.locationName,
            volume: p.latestVolume,
            volumeChangePct: p.volumeChangePct,
            earliestPeriod: p.earliestPeriod,
            latestPeriod: p.latestPeriod,
            trendInterest: p.latestTrendInterest,
            trendDirection: p.trendDirection,
            sourceType: p.sourceTypes[0] || null,
            isActive: kw.is_active,
          });
        }
      } else {
        built.push({
          rowKey: `cfg:${kw.id}`,
          keywordId: kw.id,
          keyword: kw.keyword,
          propertyCategory: getPropertyCategory(kw.keyword, kw.category),
          locationId: kw.location_id,
          locationName: kw.location_name || "All Chennai Corridors",
          volume: null,
          volumeChangePct: null,
          earliestPeriod: null,
          latestPeriod: null,
          trendInterest: null,
          trendDirection: "insufficient_data",
          sourceType: null,
          isActive: kw.is_active,
        });
      }
    }

    return built;
  }, [keywords, pairs]);

  // Dynamic category counts generated directly from database rows
  const categoryEntries = useMemo(() => {
    const counts = new Map<string, number>();
    for (const r of rows) {
      counts.set(r.propertyCategory, (counts.get(r.propertyCategory) || 0) + 1);
    }
    return Array.from(counts.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [rows]);

  const filteredRows = useMemo(() => {
    const q = localSearch.trim().toLowerCase();
    return rows.filter((r) => {
      if (localCategory && r.propertyCategory !== localCategory) return false;
      if (selectedLocationId === ALL_CORRIDORS_FILTER) {
        if (r.locationId !== null) return false;
      } else if (selectedLocationId) {
        if (String(r.locationId || "") !== selectedLocationId) return false;
      }
      if (q) {
        const hay = `${r.keyword} ${r.locationName} ${r.propertyCategory}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, localCategory, selectedLocationId, localSearch]);

  const hasFilters = Boolean(localCategory || selectedLocationId || localSearch.trim());

  const resetFilters = () => {
    setLocalCategory("");
    setLocalSearch("");
    onLocationChange("");
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-5 py-4">
        <div className="flex flex-col justify-between gap-3 lg:flex-row lg:items-center">
          <div className="flex items-start gap-2.5">
            <GitMerge className="mt-0.5 h-4 w-4 shrink-0 text-indigo-600" />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-bold text-slate-900">
                  Keyword + Location Analysis
                </h2>
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                  {filteredRows.length} keyword{filteredRows.length === 1 ? "" : "s"}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                Configured property search keywords, categories, and assigned Chennai locations.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={localSearch}
                onChange={(e) => setLocalSearch(e.target.value)}
                placeholder="Search keyword..."
                aria-label="Filter by search keyword"
                className="h-8 w-44 rounded-lg border border-slate-300 bg-white pl-8 pr-2.5 text-xs text-slate-900 placeholder-slate-400 focus:border-brand-500 focus:outline-none"
              />
            </div>

            <select
              aria-label="Filter by property category"
              value={localCategory}
              onChange={(e) => setLocalCategory(e.target.value)}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
            >
              <option value="">All Categories ({categoryEntries.length})</option>
              {categoryEntries.map(([cat, count]) => (
                <option key={cat} value={cat}>
                  {cat} ({count})
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by Chennai location"
              value={selectedLocationId}
              onChange={(e) => onLocationChange(e.target.value)}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
            >
              <option value="">All Assignments ({rows.length})</option>
              <option value={ALL_CORRIDORS_FILTER}>All Chennai Corridors</option>
              {locations.map((loc) => (
                <option key={loc.location_id} value={String(loc.location_id)}>
                  {loc.location_name}
                </option>
              ))}
            </select>

            {hasFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                <RotateCcw className="h-3 w-3" />
                Reset
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              <th className="px-4 py-3">Search Keyword</th>
              <th className="px-3 py-3">Property Category</th>
              <th className="px-3 py-3">Assigned Location</th>
              <th className="px-3 py-3 text-right">Search Volume</th>
              <th className="px-3 py-3 text-right">Search Interest</th>
              <th className="px-3 py-3">Trend</th>
              <th className="px-4 py-3">Source</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {loading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  Loading configured keywords and locations...
                </td>
              </tr>
            ) : filteredRows.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  No configured keywords match the selected filters.
                </td>
              </tr>
            ) : (
              filteredRows.map((row) => (
                <tr
                  key={row.rowKey}
                  onClick={() => onSelectKeyword(row.keywordId)}
                  className="cursor-pointer transition hover:bg-slate-50"
                >
                  <td className="px-4 py-3 font-semibold text-slate-900">
                    {row.keyword}
                  </td>

                  <td className="whitespace-nowrap px-3 py-3">
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-700">
                      {row.propertyCategory}
                    </span>
                  </td>

                  <td className="whitespace-nowrap px-3 py-3 font-medium text-slate-800">
                    {row.locationName}
                  </td>

                  <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                    {row.volume !== null ? (
                      <div>
                        <span className="font-bold text-slate-900">
                          {row.volume.toLocaleString()} / mo
                        </span>
                        {row.volumeChangePct !== null &&
                          row.earliestPeriod &&
                          row.latestPeriod && (
                            <div
                              className={`text-[10px] font-medium ${
                                row.volumeChangePct >= 0 ? "text-emerald-700" : "text-rose-700"
                              }`}
                            >
                              {row.volumeChangePct >= 0 ? "+" : ""}
                              {row.volumeChangePct}% ({formatPeriodLabel(row.earliestPeriod)}–
                              {formatPeriodLabel(row.latestPeriod)})
                            </div>
                          )}
                      </div>
                    ) : (
                      <span className="text-slate-400">{NA_LABEL}</span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                    {row.trendInterest !== null ? (
                      <span className="font-semibold text-amber-800">
                        {row.trendInterest} / 100
                      </span>
                    ) : (
                      <span className="text-slate-400">{NA_LABEL}</span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-3 py-3">
                    {row.sourceType ? (
                      <TrendDirectionBadge direction={row.trendDirection} />
                    ) : (
                      <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {INSUFFICIENT_LABEL}
                      </span>
                    )}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3">
                    {row.sourceType ? (
                      <SourceTypeBadge sourceType={row.sourceType} />
                    ) : (
                      <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                        {NOT_CONNECTED_LABEL}
                      </span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
};
