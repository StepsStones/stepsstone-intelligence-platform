import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Plus,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";
import {
  classifyKeywordDeterministic,
  INTENT_OPTIONS,
} from "./keywordClassifier";
import { formatPeriodLabel } from "./keywordAnalyticsUtils";

interface CustomKeywordResearchPanelProps {
  locations: SearchLocationSummaryRead[];
  categories: string[];
  initialKeywords?: string;
  onClose: () => void;
  onSaved: () => void;
}

const AUDIENCE_OPTIONS = [
  { value: "geoTargetConstants/1007809", label: "Chennai City" },
  { value: "geoTargetConstants/20469", label: "Tamil Nadu State" },
  { value: "geoTargetConstants/2356", label: "India" },
];

const DEFAULT_CATEGORIES = [
  "Apartments & Flats",
  "Residential Plots",
  "Villas",
  "Senior Living",
  "Commercial Properties",
  "Gated Communities",
  "Affordable Housing",
  "Luxury Housing",
  "Property Investment",
  "Approval-Related Searches",
];

function formatInrFromMicros(micros?: number | null): string {
  if (micros == null) return "—";
  return `₹${(micros / 1_000_000).toFixed(2)}`;
}

export const CustomKeywordResearchPanel: React.FC<
  CustomKeywordResearchPanelProps
> = ({ locations, categories, initialKeywords = "", onClose, onSaved }) => {
  const [rawInput, setRawInput] = useState(initialKeywords);
  const [locationId, setLocationId] = useState<string>("");
  const [category, setCategory] = useState<string>("Apartments & Flats");
  const [intent, setIntent] = useState<string>("property_discovery");
  const [geoTarget, setGeoTarget] = useState<string>("geoTargetConstants/1007809");
  const [includeRelated, setIncludeRelated] = useState(true);

  // Track manual overrides so auto-classification never fights the user
  const [manualLoc, setManualLoc] = useState(false);
  const [manualCat, setManualCat] = useState(false);
  const [manualIntent, setManualIntent] = useState(false);
  const [autoDetected, setAutoDetected] = useState<string[]>([]);

  const [checking, setChecking] = useState(false);
  const [researching, setResearching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  const [cacheResult, setCacheResult] = useState<Record<string, any> | null>(null);
  const [apiResults, setApiResults] = useState<any[]>([]);
  const [relatedSuggestions, setRelatedSuggestions] = useState<any[]>([]);
  const [selectedToSave, setSelectedToSave] = useState<Set<string>>(new Set());
  const [chartKeyword, setChartKeyword] = useState<string | null>(null);

  const categoryOptions = useMemo(() => {
    const merged = new Set([...DEFAULT_CATEGORIES, ...categories]);
    return Array.from(merged).sort();
  }, [categories]);

  const parsedKeywords = useMemo(
    () =>
      Array.from(
        new Set(
          rawInput
            .split(/[\n,]+/)
            .map((k) => k.trim().replace(/\s+/g, " "))
            .filter(Boolean)
        )
      ),
    [rawInput]
  );

  // Deterministic auto-classification (zero AI calls)
  useEffect(() => {
    if (parsedKeywords.length === 0) {
      setAutoDetected([]);
      return;
    }
    const suggestion = classifyKeywordDeterministic(parsedKeywords[0], locations);
    const detected: string[] = [];
    if (!manualLoc && suggestion.locationId !== null) {
      setLocationId(String(suggestion.locationId));
      detected.push("Location");
    }
    if (!manualCat && suggestion.category) {
      const matched =
        categoryOptions.find(
          (c) => c.toLowerCase() === suggestion.category!.toLowerCase()
        ) || suggestion.category;
      setCategory(matched);
      detected.push("Category");
    }
    if (!manualIntent && suggestion.intent) {
      setIntent(suggestion.intent);
      detected.push("Intent");
    }
    setAutoDetected(detected);
  }, [parsedKeywords, locations, categoryOptions, manualLoc, manualCat, manualIntent]);

  // Close drawer on Escape
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const combinedResults = useMemo(() => {
    const cached = (cacheResult?.cached || []) as any[];
    return [...cached, ...apiResults];
  }, [cacheResult, apiResults]);

  const activeChartRow = useMemo(() => {
    if (combinedResults.length === 0) return null;
    if (chartKeyword) {
      return (
        combinedResults.find((r) => r.keyword === chartKeyword) || combinedResults[0]
      );
    }
    return combinedResults[0];
  }, [combinedResults, chartKeyword]);

  const chartData = useMemo(
    () =>
      (activeChartRow?.monthly_search_volumes || []).map((m: any) => ({
        label: formatPeriodLabel(m.period),
        searches: m.monthly_searches,
      })),
    [activeChartRow]
  );

  const hasUnavailableResult = useMemo(
    () =>
      apiResults.some(
        (r) =>
          (!r.monthly_search_volumes || r.monthly_search_volumes.length === 0) &&
          r.avg_monthly_searches == null
      ),
    [apiResults]
  );

  const handleCheckCache = async () => {
    if (parsedKeywords.length === 0) {
      setError("Enter at least one property keyword (comma or newline separated).");
      return;
    }
    setError(null);
    setSaveMessage(null);
    setApiResults([]);
    setRelatedSuggestions([]);
    setChecking(true);
    try {
      const res = await searchIntelligenceClient.checkCustomKeywordsCache({
        keywords: parsedKeywords,
        location_id: locationId ? Number(locationId) : null,
        geo_target_constant: geoTarget,
      });
      setCacheResult(res);
      const cachedList = (res.cached || []) as any[];
      if (cachedList.length > 0) setChartKeyword(cachedList[0].keyword);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to check keyword cache.");
    } finally {
      setChecking(false);
    }
  };

  const handleConfirmResearch = async () => {
    const pendingList = [
      ...((cacheResult?.existing_pending || []) as string[]),
      ...((cacheResult?.new_keywords || []) as string[]),
    ];
    if (pendingList.length === 0) return;

    setError(null);
    setSaveMessage(null);
    setResearching(true);
    try {
      const res = await searchIntelligenceClient.researchCustomKeywords({
        keywords: pendingList,
        location_id: locationId ? Number(locationId) : null,
        geo_target_constant: geoTarget,
        include_related: includeRelated,
        confirmed: true,
      });
      const fetched = (res.results || []) as any[];
      setApiResults(fetched);
      setRelatedSuggestions((res.related_suggestions || []) as any[]);
      if (fetched.length > 0) {
        setChartKeyword(fetched[0].keyword);
        setSelectedToSave(new Set(fetched.map((f) => f.keyword)));
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Google Ads research failed. Admin access is required for live API requests."
      );
    } finally {
      setResearching(false);
    }
  };

  const toggleSaveItem = (kw: string) => {
    setSelectedToSave((prev) => {
      const next = new Set(prev);
      if (next.has(kw)) next.delete(kw);
      else next.add(kw);
      return next;
    });
  };

  const handleSaveSelected = async (includePendingWithoutResearch = false) => {
    const allCandidates = [...apiResults, ...relatedSuggestions];
    let itemsToPersist: Array<Record<string, any>> = allCandidates
      .filter((r) => selectedToSave.has(r.keyword))
      .map((r) => {
        const auto = classifyKeywordDeterministic(r.keyword, locations);
        return {
          ...r,
          category: manualCat ? category : auto.category || category,
          location_id: manualLoc
            ? locationId
              ? Number(locationId)
              : null
            : auto.locationId ?? (locationId ? Number(locationId) : null),
          search_intent: manualIntent ? intent : auto.intent || intent,
          geo_target_constant: geoTarget,
        };
      });

    if (includePendingWithoutResearch) {
      const newKws = (cacheResult?.new_keywords || parsedKeywords) as string[];
      const existingSet = new Set(itemsToPersist.map((i) => i.keyword.toLowerCase()));
      for (const kw of newKws) {
        if (!existingSet.has(kw.toLowerCase())) {
          itemsToPersist.push({
            keyword: kw,
            category,
            location_id: locationId ? Number(locationId) : null,
            search_intent: intent,
            geo_target_constant: geoTarget,
          });
        }
      }
    }

    if (itemsToPersist.length === 0) {
      setError("Select at least one keyword to add to tracked keywords.");
      return;
    }

    setError(null);
    setSaveMessage(null);
    setSaving(true);
    try {
      const res = await searchIntelligenceClient.saveCustomKeywords({
        items: itemsToPersist,
      });
      setSaveMessage(
        `Saved ${res.saved_count} keyword(s) (${res.metrics_saved} monthly records stored, ${res.skipped_duplicates.length} duplicate(s) skipped).`
      );
      onSaved();
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to save keywords. Administrator permission is required."
      );
    } finally {
      setSaving(false);
    }
  };

  const needsApiCount =
    ((cacheResult?.existing_pending || []) as string[]).length +
    ((cacheResult?.new_keywords || []) as string[]).length;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]">
      <div
        className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl"
        role="dialog"
        aria-modal="true"
        aria-label="Custom Keyword Research Drawer"
      >
        {/* Drawer Header */}
        <div className="flex items-start justify-between gap-3 border-b border-lux-border bg-[#174B37] px-5 py-4 text-white">
          <div>
            <h2 className="font-serif text-lg font-bold">Custom Keyword Research</h2>
            <p className="mt-0.5 text-xs text-white/80">
              Auto-classifies location, category & intent deterministically before checking
              PostgreSQL cache.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="rounded-lg p-1.5 text-white/80 transition hover:bg-white/15 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Scrollable Drawer Body */}
        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {/* Keyword Input */}
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                Custom Keywords (one per line or comma-separated)
              </label>
              <span className="text-[10.5px] text-slate-500">
                {parsedKeywords.length} unique parsed
              </span>
            </div>
            <textarea
              rows={3}
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
              placeholder={"e.g.\nplot prices in Sriperumbudur\n3 bhk flats in Porur"}
              className="w-full rounded-xl border border-lux-border bg-lux-ivory/40 px-3 py-2 text-xs text-[#242424] placeholder:text-slate-400 focus:border-[#B69A65] focus:bg-white focus:outline-none"
            />
            {autoDetected.length > 0 && (
              <div className="mt-1.5 inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                <Sparkles className="h-3 w-3" />
                Auto-detected: {autoDetected.join(", ")} (editable below)
              </div>
            )}
          </div>

          {/* Classification & Audience Selectors */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                Keyword Location (not ad targeting)
              </label>
              <select
                value={locationId}
                onChange={(e) => {
                  setLocationId(e.target.value);
                  setManualLoc(true);
                }}
                className="h-9 w-full rounded-lg border border-lux-border bg-white px-2.5 text-xs focus:border-[#B69A65] focus:outline-none"
              >
                <option value="">Chennai (City-Wide)</option>
                {locations.map((l) => (
                  <option key={l.location_id} value={String(l.location_id)}>
                    {l.location_name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                Property Category
              </label>
              <select
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value);
                  setManualCat(true);
                }}
                className="h-9 w-full rounded-lg border border-lux-border bg-white px-2.5 text-xs focus:border-[#B69A65] focus:outline-none"
              >
                {categoryOptions.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                Search Intent
              </label>
              <select
                value={intent}
                onChange={(e) => {
                  setIntent(e.target.value);
                  setManualIntent(true);
                }}
                className="h-9 w-full rounded-lg border border-lux-border bg-white px-2.5 text-xs focus:border-[#B69A65] focus:outline-none"
              >
                {INTENT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-[11px] font-semibold text-slate-600">
                Google Ads Search Audience
              </label>
              <select
                value={geoTarget}
                onChange={(e) => setGeoTarget(e.target.value)}
                className="h-9 w-full rounded-lg border border-lux-border bg-white px-2.5 text-xs focus:border-[#B69A65] focus:outline-none"
              >
                {AUDIENCE_OPTIONS.map((a) => (
                  <option key={a.value} value={a.value}>
                    {a.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={includeRelated}
              onChange={(e) => setIncludeRelated(e.target.checked)}
              className="h-3.5 w-3.5 rounded accent-[#174B37]"
            />
            <Sparkles className="h-3.5 w-3.5 text-[#B69A65]" />
            Include Related Keyword Suggestions from Google Keyword Planner
          </label>

          {/* Primary Actions */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={checking || parsedKeywords.length === 0}
              onClick={handleCheckCache}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-[#174B37] px-4 text-xs font-semibold text-white transition hover:bg-[#174B37]/90 disabled:opacity-50"
            >
              {checking ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              Research Keyword
            </button>
            <button
              type="button"
              disabled={saving || parsedKeywords.length === 0}
              onClick={() => handleSaveSelected(true)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-lux-border bg-white px-3.5 text-xs font-semibold text-[#174B37] transition hover:border-[#B69A65] disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              Save as Pending
            </button>
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {saveMessage && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{saveMessage}</span>
            </div>
          )}

          {/* Confirmation Gate before Live Google Ads Request */}
          {cacheResult && needsApiCount > 0 && apiResults.length === 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50/90 px-4 py-3 text-xs text-amber-950">
              <div>
                <div className="font-bold">
                  Admin Confirmation Required — {cacheResult.proposed_api_operations} API
                  operation{cacheResult.proposed_api_operations > 1 ? "s" : ""} proposed
                  {includeRelated ? " (+1 Keyword Ideas request)" : ""}
                </div>
                <div className="mt-0.5 text-[11px] text-amber-900">
                  {needsApiCount} keyword(s) require live lookup for{" "}
                  <strong>{cacheResult.search_audience}</strong>.{" "}
                  {(cacheResult.cached || []).length} served from PostgreSQL cache.
                </div>
              </div>
              <button
                type="button"
                disabled={researching}
                onClick={handleConfirmResearch}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#174B37] px-3.5 text-xs font-semibold text-white shadow-sm hover:bg-[#174B37]/90 disabled:opacity-50"
              >
                {researching ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                Confirm & Run Read-Only Research
              </button>
            </div>
          )}

          {/* Unavailable volume explanation */}
          {hasUnavailableResult && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>
                Google Ads did not report monthly search volume for the exact phrase. Review
                the verified <strong>Related Keyword Suggestions</strong> below (reported
                directly by Google Ads Keyword Planner — monthly history is not fabricated).
              </span>
            </div>
          )}

          {/* Cached + API Results */}
          {combinedResults.length > 0 && (
            <div className="space-y-3">
              <div className="overflow-x-auto rounded-xl border border-lux-border">
                <table className="min-w-full divide-y divide-lux-border text-left text-xs">
                  <thead className="bg-lux-ivory text-[10px] font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Keyword</th>
                      <th className="px-2 py-2 text-right">Avg/Mo</th>
                      <th className="px-2 py-2 text-right">Latest</th>
                      <th className="px-2 py-2 text-right">Growth</th>
                      <th className="px-3 py-2">Bid Range</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-lux-border/60 bg-white">
                    {combinedResults.map((row) => (
                      <tr
                        key={row.keyword}
                        onClick={() => setChartKeyword(row.keyword)}
                        className={`cursor-pointer transition hover:bg-lux-ivory/60 ${
                          activeChartRow?.keyword === row.keyword ? "bg-[#B69A65]/10" : ""
                        }`}
                      >
                        <td className="px-3 py-2 font-semibold text-[#242424]">
                          <div>{row.keyword}</div>
                          <span className="text-[9.5px] font-medium text-slate-400">
                            {row.from_cache ? "PostgreSQL Cache" : "Google Ads API v26"} ·{" "}
                            {row.search_audience}
                          </span>
                        </td>
                        <td className="px-2 py-2 text-right font-bold tabular-nums text-[#174B37]">
                          {row.avg_monthly_searches != null
                            ? Math.round(row.avg_monthly_searches).toLocaleString()
                            : "Unavailable"}
                        </td>
                        <td className="px-2 py-2 text-right tabular-nums">
                          {row.latest_month_searches != null
                            ? row.latest_month_searches.toLocaleString()
                            : "—"}
                        </td>
                        <td
                          className={`px-2 py-2 text-right font-semibold tabular-nums ${
                            row.observed_period_growth_pct == null
                              ? "text-slate-400"
                              : row.observed_period_growth_pct >= 0
                              ? "text-emerald-700"
                              : "text-rose-600"
                          }`}
                        >
                          {row.observed_period_growth_pct != null
                            ? `${row.observed_period_growth_pct > 0 ? "+" : ""}${
                                row.observed_period_growth_pct
                              }%`
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-[11px] tabular-nums text-slate-600">
                          {formatInrFromMicros(row.low_top_of_page_bid_micros)}–
                          {formatInrFromMicros(row.high_top_of_page_bid_micros)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {chartData.length > 0 && (
                <div className="rounded-xl border border-lux-border bg-lux-ivory/30 p-3">
                  <div className="mb-2 text-xs font-bold text-[#174B37]">
                    12-Month Trend — {activeChartRow?.keyword}
                  </div>
                  <div className="h-40 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={chartData}>
                        <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" />
                        <XAxis dataKey="label" tick={{ fontSize: 9.5, fill: "#64748B" }} />
                        <YAxis tick={{ fontSize: 9.5, fill: "#64748B" }} width={34} />
                        <Tooltip
                          contentStyle={{
                            borderRadius: "8px",
                            borderColor: "#E7E2D9",
                            fontSize: "11px",
                          }}
                        />
                        <Line
                          type="monotone"
                          dataKey="searches"
                          name="Searches"
                          stroke="#174B37"
                          strokeWidth={2}
                          dot={{ r: 2.5, fill: "#B69A65" }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Related Keyword Suggestions (Bulk & Individual Selection) */}
          {relatedSuggestions.length > 0 && (
            <div className="rounded-xl border border-lux-border bg-white p-3.5">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-bold text-[#174B37]">
                  Related Keyword Suggestions ({relatedSuggestions.length})
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setSelectedToSave((prev) => {
                      const next = new Set(prev);
                      for (const s of relatedSuggestions) next.add(s.keyword);
                      return next;
                    })
                  }
                  className="text-[11px] font-semibold text-[#B69A65] hover:underline"
                >
                  Select All
                </button>
              </div>
              <div className="max-h-56 divide-y divide-lux-border/60 overflow-y-auto text-xs">
                {relatedSuggestions.map((s) => (
                  <label
                    key={s.keyword}
                    className="flex cursor-pointer items-center justify-between gap-2 py-1.5 hover:bg-lux-ivory/50"
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedToSave.has(s.keyword)}
                        onChange={() => toggleSaveItem(s.keyword)}
                        className="h-3.5 w-3.5 rounded accent-[#174B37]"
                      />
                      <span className="font-medium text-[#242424]">{s.keyword}</span>
                    </span>
                    <span className="tabular-nums text-slate-600">
                      {s.avg_monthly_searches != null
                        ? `${Math.round(s.avg_monthly_searches).toLocaleString()} / mo`
                        : "Unavailable"}
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Sticky Drawer Footer */}
        {(apiResults.length > 0 || relatedSuggestions.length > 0) && (
          <div className="flex items-center justify-between gap-2 border-t border-lux-border bg-lux-ivory/50 px-5 py-3">
            <span className="text-xs text-slate-600">
              {selectedToSave.size} keyword(s) selected
            </span>
            <button
              type="button"
              disabled={saving || selectedToSave.size === 0}
              onClick={() => handleSaveSelected(false)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-[#B69A65] px-4 text-xs font-bold text-white shadow-sm hover:bg-[#B69A65]/90 disabled:opacity-50"
            >
              {saving ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Add to Tracked Keywords
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
