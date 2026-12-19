import React, { useMemo, useState } from "react";
import { ArrowDownUp, Plus, Search } from "lucide-react";
import type {
  KeywordMetricRead,
  KeywordRead,
  SearchLocationSummaryRead,
} from "../../types/searchIntelligence";
import {
  type KeywordLocationPairInsight,
  BUSINESS_PROPERTY_CATEGORIES,
  NA_LABEL,
  formatCompetitionLabel,
  formatPeriodLabel,
  formatTimestamp,
  getPropertyCategory,
} from "./keywordAnalyticsUtils";
import { SourceTypeBadge, TrendDirectionBadge } from "./SearchOverviewCards";

type SortColumn =
  | "keyword"
  | "property_category"
  | "location"
  | "search_volume"
  | "trend"
  | "updated_at";

interface KeywordIntelligencePanelProps {
  keywords: KeywordRead[];
  filteredMetrics: KeywordMetricRead[];
  pairInsights: KeywordLocationPairInsight[];
  hasNarrowMetricFilter: boolean;
  locations: SearchLocationSummaryRead[];
  loading: boolean;
  isActiveFilter: string;
  onIsActiveFilterChange: (val: string) => void;
  onSelectKeyword: (keywordId: number) => void;
  onCreateKeyword: (payload: {
    keyword: string;
    category: string;
    location_id?: number | null;
  }) => Promise<void>;
  onToggleKeywordActive: (kw: KeywordRead) => Promise<void>;
  onUpdateKeywordLocation?: (keywordId: number, locationId: number | null) => Promise<void>;
}

const PAGE_SIZE = 15;

export const KeywordIntelligencePanel: React.FC<KeywordIntelligencePanelProps> = ({
  keywords,
  filteredMetrics,
  pairInsights,
  hasNarrowMetricFilter,
  locations,
  loading,
  isActiveFilter,
  onIsActiveFilterChange,
  onSelectKeyword,
  onCreateKeyword,
  onToggleKeywordActive,
  onUpdateKeywordLocation,
}) => {
  const [sortCol, setSortCol] = useState<SortColumn>("keyword");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);

  const [showAddForm, setShowAddForm] = useState(false);
  const [newKw, setNewKw] = useState("");
  const [newCategory, setNewCategory] = useState<string>(BUSINESS_PROPERTY_CATEGORIES[0]);
  const [newLocId, setNewLocId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const metricsByKw = useMemo(() => {
    const map = new Map<number, KeywordMetricRead[]>();
    for (const m of filteredMetrics) {
      const list = map.get(m.keyword_id) || [];
      list.push(m);
      map.set(m.keyword_id, list);
    }
    return map;
  }, [filteredMetrics]);

  const pairsByKw = useMemo(() => {
    const map = new Map<number, KeywordLocationPairInsight[]>();
    for (const p of pairInsights) {
      const list = map.get(p.keywordId) || [];
      list.push(p);
      map.set(p.keywordId, list);
    }
    return map;
  }, [pairInsights]);

  const enrichedRows = useMemo(() => {
    return keywords
      .filter((kw) => {
        if (isActiveFilter === "true") return kw.is_active;
        if (isActiveFilter === "false") return !kw.is_active;
        return true;
      })
      .map((kw) => {
        const kwMetrics = (metricsByKw.get(kw.id) || [])
          .slice()
          .sort((a, b) => b.search_period.localeCompare(a.search_period));
        const latestMetric = kwMetrics[0] || null;
        const kwPairs = pairsByKw.get(kw.id) || [];
        const primaryPair = kwPairs[0] || null;

        const propertyCategory = getPropertyCategory(kw.keyword, kw.category);
        const effectiveVolume =
          kwMetrics.length > 0
            ? latestMetric?.average_monthly_searches ?? null
            : hasNarrowMetricFilter
            ? null
            : kw.latest_search_volume;
        const effectiveCompetition =
          kwMetrics.length > 0
            ? latestMetric?.competition_level ?? null
            : hasNarrowMetricFilter
            ? null
            : kw.latest_competition_level;
        const effectiveTrendInterest =
          kwMetrics.length > 0
            ? latestMetric?.trend_interest ?? null
            : hasNarrowMetricFilter
            ? null
            : kw.latest_trend_interest;

        const effectiveSourceType = latestMetric?.source_type || primaryPair?.sourceTypes[0] || null;
        const lastCollectedAt =
          latestMetric?.collected_at || primaryPair?.lastCollectedAt || null;

        const effectiveLocation =
          kw.location_name ||
          (kwMetrics.length > 0
            ? Array.from(new Set(kwMetrics.map((m) => m.location_name))).join(", ")
            : "All Chennai Corridors");

        const effectiveTrendDirection =
          primaryPair?.trendDirection || kw.latest_trend_direction || "insufficient_data";

        return {
          kw,
          propertyCategory,
          effectiveLocation,
          effectiveVolume,
          effectiveCompetition,
          effectiveTrendInterest,
          effectiveSourceType,
          lastCollectedAt,
          effectiveTrendDirection,
          primaryPair,
          sortDate: lastCollectedAt || kw.updated_at,
        };
      });
  }, [keywords, metricsByKw, pairsByKw, hasNarrowMetricFilter, isActiveFilter]);

  const sortedRows = useMemo(() => {
    const dir = sortOrder === "asc" ? 1 : -1;
    return enrichedRows.slice().sort((a, b) => {
      switch (sortCol) {
        case "keyword":
          return a.kw.keyword.localeCompare(b.kw.keyword) * dir;
        case "property_category":
          return a.propertyCategory.localeCompare(b.propertyCategory) * dir;
        case "location":
          return a.effectiveLocation.localeCompare(b.effectiveLocation) * dir;
        case "search_volume": {
          const av = a.effectiveVolume ?? -1;
          const bv = b.effectiveVolume ?? -1;
          if (av !== bv) return (av - bv) * dir;
          return a.kw.keyword.localeCompare(b.kw.keyword);
        }
        case "trend": {
          const at = a.effectiveTrendDirection || "zzz";
          const bt = b.effectiveTrendDirection || "zzz";
          return at.localeCompare(bt) * dir;
        }
        case "updated_at":
          return a.sortDate.localeCompare(b.sortDate) * dir;
        default:
          return 0;
      }
    });
  }, [enrichedRows, sortCol, sortOrder]);

  const totalPages = Math.max(1, Math.ceil(sortedRows.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageItems = sortedRows.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const toggleSort = (col: SortColumn) => {
    if (sortCol === col) {
      setSortOrder((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortCol(col);
      setSortOrder(col === "search_volume" || col === "updated_at" ? "desc" : "asc");
    }
    setPage(1);
  };

  const handleAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newKw.trim()) return;
    setSubmitting(true);
    setFormError(null);
    try {
      await onCreateKeyword({
        keyword: newKw.trim(),
        category: newCategory,
        location_id: newLocId ? Number(newLocId) : null,
      });
      setNewKw("");
      setNewLocId("");
      setShowAddForm(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to add keyword.");
    } finally {
      setSubmitting(false);
    }
  };

  const renderSortHeader = (label: string, col: SortColumn, alignRight = false) => (
    <button
      type="button"
      onClick={() => toggleSort(col)}
      className={`inline-flex items-center gap-1 font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-900 ${
        alignRight ? "justify-end" : ""
      }`}
    >
      <span>{label}</span>
      <ArrowDownUp
        className={`h-3 w-3 shrink-0 ${sortCol === col ? "text-brand-600" : "text-slate-400"}`}
      />
    </button>
  );

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-5 py-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <Search className="h-4 w-4 text-brand-600" />
              <h3 className="text-sm font-bold text-slate-900">Configured Property Keywords</h3>
              <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                {sortedRows.length} configured
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Manage tracked search terms, assigned corridors, and active status.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter keyword state"
              value={isActiveFilter}
              onChange={(e) => {
                onIsActiveFilterChange(e.target.value);
                setPage(1);
              }}
              className="h-8 rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
            >
              <option value="">All Keywords</option>
              <option value="true">Active Only</option>
              <option value="false">Paused Only</option>
            </select>

            <button
              type="button"
              onClick={() => setShowAddForm((v) => !v)}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white transition hover:bg-brand-700"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Property Keyword
            </button>
          </div>
        </div>

        {showAddForm && (
          <form
            onSubmit={handleAddSubmit}
            className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3.5"
          >
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
              <input
                type="text"
                required
                value={newKw}
                onChange={(e) => setNewKw(e.target.value)}
                placeholder="e.g. villa plots in Porur, gated community OMR"
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-brand-500 focus:outline-none sm:col-span-2"
              />
              <select
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
              >
                {BUSINESS_PROPERTY_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <select
                value={newLocId}
                onChange={(e) => setNewLocId(e.target.value)}
                className="h-9 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
              >
                <option value="">All Chennai Corridors</option>
                {locations.map((loc) => (
                  <option key={loc.location_id} value={String(loc.location_id)}>
                    {loc.location_name}
                  </option>
                ))}
              </select>
            </div>
            <div className="mt-2.5 flex items-center justify-between">
              {formError ? (
                <span className="text-xs font-medium text-rose-600">{formError}</span>
              ) : (
                <span className="text-[11px] text-slate-500">
                  New keywords start active with &ldquo;{NA_LABEL}&rdquo; until live metrics are
                  collected.
                </span>
              )}
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setShowAddForm(false)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-50"
                >
                  {submitting ? "Saving..." : "Save Keyword"}
                </button>
              </div>
            </div>
          </form>
        )}
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 text-[11px]">
            <tr>
              <th className="px-4 py-3">{renderSortHeader("Property Search Term", "keyword")}</th>
              <th className="px-3 py-3">
                {renderSortHeader("Property Category", "property_category")}
              </th>
              <th className="px-3 py-3">{renderSortHeader("Assigned Location", "location")}</th>
              <th className="px-3 py-3 text-right">
                {renderSortHeader("Monthly Searches", "search_volume", true)}
              </th>
              <th className="px-3 py-3 text-right font-semibold uppercase tracking-wider text-slate-500">
                Search Interest
              </th>
              <th className="px-3 py-3">{renderSortHeader("Trend", "trend")}</th>
              <th className="px-3 py-3">{renderSortHeader("Source", "updated_at")}</th>
              <th className="px-4 py-3 text-right font-semibold uppercase tracking-wider text-slate-500">
                Tracking
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {loading ? (
              <tr>
                <td colSpan={8} className="px-4 py-10 text-center text-slate-500">
                  Loading configured keywords...
                </td>
              </tr>
            ) : pageItems.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-10 text-center text-slate-500">
                  No configured keywords match the selected filter.
                </td>
              </tr>
            ) : (
              pageItems.map((row) => {
                const { kw, primaryPair } = row;
                return (
                  <tr
                    key={kw.id}
                    onClick={() => onSelectKeyword(kw.id)}
                    className="cursor-pointer transition hover:bg-slate-50/80"
                  >
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{kw.keyword}</div>
                      {kw.description && (
                        <div className="mt-0.5 max-w-xs truncate text-[11px] text-slate-500">
                          {kw.description}
                        </div>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3">
                      <span className="inline-flex rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-700">
                        {row.propertyCategory}
                      </span>
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 font-medium text-slate-700">
                      {onUpdateKeywordLocation ? (
                        <select
                          aria-label={`Assigned location for ${kw.keyword}`}
                          value={kw.location_id !== null ? String(kw.location_id) : ""}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => {
                            e.stopPropagation();
                            const val = e.target.value;
                            onUpdateKeywordLocation(kw.id, val ? Number(val) : null);
                          }}
                          className="h-7 rounded-md border border-slate-200 bg-white px-2 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
                        >
                          <option value="">All Chennai Corridors</option>
                          {locations.map((loc) => (
                            <option key={loc.location_id} value={String(loc.location_id)}>
                              {loc.location_name}
                            </option>
                          ))}
                        </select>
                      ) : (
                        row.effectiveLocation
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                      <div className="font-semibold text-slate-900">
                        {row.effectiveVolume !== null
                          ? `${row.effectiveVolume.toLocaleString()} / mo`
                          : NA_LABEL}
                      </div>
                      {row.effectiveCompetition && (
                        <div className="text-[10px] text-slate-500">
                          {formatCompetitionLabel(row.effectiveCompetition)}
                        </div>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                      {row.effectiveTrendInterest !== null ? (
                        <span className="font-semibold text-amber-800">
                          {row.effectiveTrendInterest} / 100
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">{NA_LABEL}</span>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3">
                      <TrendDirectionBadge direction={row.effectiveTrendDirection} />
                      {primaryPair && primaryPair.periodCount >= 2 && (
                        <div className="mt-1 text-[10px] text-slate-600">
                          {formatPeriodLabel(primaryPair.earliestPeriod)}–
                          {formatPeriodLabel(primaryPair.latestPeriod)}
                        </div>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-3 py-3">
                      <SourceTypeBadge sourceType={row.effectiveSourceType} />
                      {row.lastCollectedAt && (
                        <div className="mt-0.5 text-[10px] text-slate-500">
                          {formatTimestamp(row.lastCollectedAt)}
                        </div>
                      )}
                    </td>

                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleKeywordActive(kw);
                        }}
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition ${
                          kw.is_active
                            ? "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                            : "border-slate-200 bg-slate-100 text-slate-600 hover:bg-slate-200"
                        }`}
                      >
                        {kw.is_active ? "Enabled" : "Disabled"}
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {sortedRows.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-4 py-3 text-xs text-slate-600">
          <span>
            Showing {(safePage - 1) * PAGE_SIZE + 1}–
            {Math.min(safePage * PAGE_SIZE, sortedRows.length)} of {sortedRows.length} configured
            keywords (Page {safePage} of {totalPages})
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
