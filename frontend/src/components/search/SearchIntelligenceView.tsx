import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ChevronRight,
  Plus,
  Search,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type {
  KeywordDetailResponse,
  KeywordRead,
  SearchLocationSummaryRead,
} from "../../types/searchIntelligence";
import type { SearchSubPage } from "../layout/SidebarNav";
import { BulkResearchModal } from "./BulkResearchModal";
import { BusinessInsightCard } from "./BusinessInsightCard";
import { CustomKeywordResearchPanel } from "./CustomKeywordResearchPanel";
import { ExecutiveKPICard } from "./ExecutiveKPICard";
import { KeywordDetailDrawer } from "./KeywordDetailDrawer";
import { LocationIntelligenceWorkspace } from "./LocationIntelligenceWorkspace";
import { ManagementReportsView } from "./ManagementReportsView";
import { formatPeriodLabel } from "./keywordAnalyticsUtils";

type ModulePage = SearchSubPage;

const PAGE_LABELS: Record<SearchSubPage, string> = {
  overview: "Market Overview",
  locations: "Location Intelligence",
  demand: "Customer Search Demand",
  competitors: "Brand & Competitors",
  opportunities: "Business Opportunities",
  reports: "Management Reports",
};

interface SearchIntelligenceViewProps {
  activePage?: SearchSubPage;
  onSelectPage?: (page: SearchSubPage) => void;
}

interface CompetitorBrand {
  id?: number;
  name: string;
  is_own_brand: boolean;
  segment: string;
  tracked_keywords: string[];
  tracked_keyword_count: number;
  keywords_with_valid_data?: number;
  has_metrics: boolean;
  calculated_avg_monthly_searches?: number | null;
  google_reported_avg_searches?: number | null;
  avg_monthly_searches: number | null;
  latest_period_total_searches?: number | null;
  mom_growth_pct?: number | null;
  observed_period_growth_pct?: number | null;
  advertising_competition?: string | null;
}

export const SearchIntelligenceView: React.FC<SearchIntelligenceViewProps> = ({
  activePage: controlledPage,
  onSelectPage,
}) => {
  const [internalPage, setInternalPage] = useState<ModulePage>("overview");
  const activePage = controlledPage ?? internalPage;
  const setActivePage = (page: ModulePage) => {
    if (onSelectPage) onSelectPage(page);
    else setInternalPage(page);
  };
  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [insights, setInsights] = useState<Record<string, any> | null>(null);
  const [competitors, setCompetitors] = useState<{
    brands: CompetitorBrand[];
    own_brand_summary?: Record<string, any>;
    disclaimer: string;
  } | null>(null);
  const [locations, setLocations] = useState<SearchLocationSummaryRead[]>([]);
  const [allKeywords, setAllKeywords] = useState<KeywordRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Synchronized selected location across Location Intelligence & filters
  const [selectedLocationId, setSelectedLocationId] = useState<number | null>(null);
  const [locationData, setLocationData] = useState<Record<string, any> | null>(null);
  const [loadingLocation, setLoadingLocation] = useState(false);

  // Market Overview trend filters (neutral market-wide view)
  const [trendCategory, setTrendCategory] = useState("");
  const [trendAudience, setTrendAudience] = useState<"all" | "city_wide" | "corridor_specific">("all");
  const [filteredTrendPoints, setFilteredTrendPoints] = useState<any[]>([]);

  // Customer Search Demand filters & Custom Keyword Research panel
  const [demandSearch, setDemandSearch] = useState("");
  const [demandCategory, setDemandCategory] = useState("");
  const [demandIntent, setDemandIntent] = useState("");
  const [demandLocation, setDemandLocation] = useState("");
  const [demandAudience, setDemandAudience] = useState("");
  const [demandSource, setDemandSource] = useState<"" | "existing" | "custom">("");
  const [demandStatus, setDemandStatus] = useState<
    "" | "collected" | "unavailable" | "pending" | "stale" | "failed"
  >("collected");
  const [demandSortBy, setDemandSortBy] = useState<"avg_volume" | "latest_volume" | "growth" | "keyword">("avg_volume");
  const [demandPage, setDemandPage] = useState(1);
  const [showCustomResearch, setShowCustomResearch] = useState(false);
  const [researchPrefill, setResearchPrefill] = useState("");
  const [selectedKwIds, setSelectedKwIds] = useState<Set<number>>(new Set());
  const [bulkModal, setBulkModal] = useState<{ title: string; keywords: KeywordRead[] } | null>(null);

  // Keyword Detail Drawer
  const [keywordDetail, setKeywordDetail] = useState<KeywordDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ovRes, insRes, compRes, locRes, kwRes] = await Promise.all([
        searchIntelligenceClient.getExecutiveOverview(),
        searchIntelligenceClient.getDeterministicInsights(),
        searchIntelligenceClient.listCompetitors(),
        searchIntelligenceClient.listLocations(),
        searchIntelligenceClient.listKeywords({
          q: "",
          category: "",
          location_id: "",
          is_active: "true",
          page: 1,
          page_size: 200,
        }),
      ]);
      setOverview(ovRes);
      setInsights(insRes);
      setCompetitors(compRes);
      setLocations(locRes);
      setAllKeywords(kwRes.items);

      // Default selected location neutrally (first alphabetically, no location prioritized)
      setSelectedLocationId((prev) => {
        if (prev !== null) return prev;
        return locRes[0]?.location_id ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Search Intelligence.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Fetch location-specific PostgreSQL keyword ranking whenever selected location changes
  useEffect(() => {
    if (selectedLocationId === null) return;
    setLoadingLocation(true);
    searchIntelligenceClient
      .getLocationKeywordRanking(selectedLocationId)
      .then((res) => setLocationData(res))
      .catch(() => setLocationData(null))
      .finally(() => setLoadingLocation(false));
  }, [selectedLocationId]);

  const openKeyword = async (keywordId: number) => {
    setLoadingDetail(true);
    setKeywordDetail(null);
    try {
      setKeywordDetail(await searchIntelligenceClient.getKeywordDetail(keywordId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load keyword details.");
    } finally {
      setLoadingDetail(false);
    }
  };

  // Fetch server-side filtered 12-month trends for Market Overview
  useEffect(() => {
    searchIntelligenceClient
      .getFilteredTrends({
        category: trendCategory || undefined,
        keyword_type: trendAudience === "all" ? undefined : trendAudience,
      })
      .then((res) => setFilteredTrendPoints(res.series || []))
      .catch(() => setFilteredTrendPoints(overview?.monthly_trends || []));
  }, [trendCategory, trendAudience, overview]);

  const categoryChartData = useMemo(
    () =>
      (overview?.top_categories || [])
        .filter((c: any) => c.mean_monthly_searches != null && c.category !== "Competitor Branded" && c.category !== "Developers & Promoters")
        .slice(0, 10)
        .map((c: any) => ({
          name: c.category,
          avg: Math.round(c.mean_monthly_searches),
          keywords: c.keyword_count,
        })),
    [overview]
  );

  const topKeywords: any[] = overview?.top_property_keywords || [];
  const mostSearchedKeyword = topKeywords[0] || null;

  const STATUS_META: Record<
    string,
    { label: string; badgeClass: string; tooltip: string; order: number }
  > = {
    collected: {
      label: "Collected",
      badgeClass: "bg-emerald-50 text-emerald-700",
      tooltip: "Valid monthly historical search data collected.",
      order: 0,
    },
    stale: {
      label: "Stale",
      badgeClass: "bg-sky-50 text-sky-700",
      tooltip: "Existing monthly data is older than 45 days and needs refreshing.",
      order: 1,
    },
    unavailable: {
      label: "Unavailable",
      badgeClass: "bg-amber-50 text-amber-700",
      tooltip: "Research completed, but Google Ads did not return monthly search volume.",
      order: 2,
    },
    failed: {
      label: "Failed",
      badgeClass: "bg-rose-50 text-rose-700",
      tooltip: "Latest collection attempt failed; any previous valid data is preserved.",
      order: 3,
    },
    pending: {
      label: "Pending",
      badgeClass: "bg-slate-100 text-slate-600",
      tooltip: "Keyword has not yet been researched.",
      order: 4,
    },
  };

  const demandStatusCounts = useMemo(() => {
    const counts = { collected: 0, unavailable: 0, pending: 0, stale: 0, failed: 0 };
    for (const k of allKeywords) {
      const st = (k.collection_status || "pending") as keyof typeof counts;
      if (st in counts) counts[st] += 1;
    }
    return counts;
  }, [allKeywords]);

  const demandFiltered = useMemo(() => {
    const q = demandSearch.trim().toLowerCase();
    const list = allKeywords.filter((k) => {
      if (demandCategory && k.category !== demandCategory) return false;
      if (demandIntent && k.search_intent !== demandIntent) return false;
      if (demandLocation === "city_wide" && k.location_id !== null) return false;
      if (
        demandLocation &&
        demandLocation !== "city_wide" &&
        String(k.location_id ?? "") !== demandLocation
      )
        return false;
      if (demandAudience && k.target_geo_constant !== demandAudience) return false;
      const isCustom = (k.description || "").toLowerCase().includes("custom keyword");
      if (demandSource === "custom" && !isCustom) return false;
      if (demandSource === "existing" && isCustom) return false;
      const st = k.collection_status || "pending";
      if (demandStatus && st !== demandStatus) return false;
      if (q && !k.keyword.toLowerCase().includes(q)) return false;
      return true;
    });
    return list.slice().sort((a, b) => {
      const aOrder = STATUS_META[a.collection_status || "pending"]?.order ?? 4;
      const bOrder = STATUS_META[b.collection_status || "pending"]?.order ?? 4;
      if (aOrder !== bOrder) return aOrder - bOrder;
      if (demandSortBy === "keyword") return a.keyword.localeCompare(b.keyword);
      if (demandSortBy === "latest_volume") {
        return (b.latest_search_volume ?? -1) - (a.latest_search_volume ?? -1);
      }
      if (demandSortBy === "growth") {
        return (b.observed_period_growth_pct ?? -99999) - (a.observed_period_growth_pct ?? -99999);
      }
      return (
        (b.avg_monthly_searches ?? b.latest_search_volume ?? -1) -
        (a.avg_monthly_searches ?? a.latest_search_volume ?? -1)
      );
    });
  }, [
    allKeywords,
    demandSearch,
    demandCategory,
    demandIntent,
    demandLocation,
    demandAudience,
    demandSource,
    demandStatus,
    demandSortBy,
  ]);

  const DEMAND_PAGE_SIZE = 20;
  const demandTotalPages = Math.max(1, Math.ceil(demandFiltered.length / DEMAND_PAGE_SIZE));
  const demandPaged = useMemo(() => {
    const safePage = Math.min(demandPage, demandTotalPages);
    const start = (safePage - 1) * DEMAND_PAGE_SIZE;
    return demandFiltered.slice(start, start + DEMAND_PAGE_SIZE);
  }, [demandFiltered, demandPage, demandTotalPages]);

  const uniqueCategories = useMemo(
    () => Array.from(new Set(allKeywords.map((k) => k.category))).sort(),
    [allKeywords]
  );

  const ownBrand = competitors?.brands.find((b) => b.is_own_brand);
  const compChartData = useMemo(
    () =>
      (competitors?.brands || [])
        .filter((b) => b.latest_period_total_searches != null)
        .map((b) => ({
          name: b.is_own_brand ? "StepsStone" : b.name,
          volume: b.latest_period_total_searches || 0,
          isOwn: b.is_own_brand,
        }))
        .sort((a, b) => b.volume - a.volume),
    [competitors]
  );

  return (
    <div className="w-full space-y-5 rounded-2xl bg-lux-ivory p-4 text-lux-ink sm:p-5">
      {/* Compact Breadcrumb + Page Heading (No Horizontal Tabs) */}
      <div className="flex flex-col justify-between gap-2 border-b border-lux-border pb-3.5 sm:flex-row sm:items-end">
        <div>
          <nav aria-label="Breadcrumb" className="mb-1 flex items-center gap-1 text-[11px] font-medium text-lux-muted">
            <span className="text-lux-gold">Search Intelligence</span>
            <ChevronRight className="h-3 w-3" />
            <span className="text-lux-coffee">{PAGE_LABELS[activePage]}</span>
          </nav>
          <h1 className="font-serif text-2xl font-bold tracking-tight text-lux-coffee">
            {PAGE_LABELS[activePage]}
          </h1>
          <p className="mt-0.5 text-xs text-lux-muted">
            Understand what homebuyers and investors are searching across Chennai&apos;s growth corridors.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="rounded-full border border-lux-border bg-white px-3 py-1 text-[11px] font-medium text-lux-coffee">
            Period: {overview?.analysis_period ? overview.analysis_period.replace("..rolling_12m", " (12 mo)") : "Loading..."}
          </span>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* PAGE 1: MARKET OVERVIEW (Overall Chennai Market — No Individual Location Prioritized) */}
      {activePage === "overview" && (
        <div className="space-y-5">
          {/* 4 Main Executive KPI Cards */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <ExecutiveKPICard
              label="Total Monitored Locations"
              value={loading ? "…" : overview?.total_corridors ?? locations.length}
              subtitle="Across Greater Chennai"
              tooltip="Total monitored localities and corridors analyzed in Location Intelligence. Click to open the interactive map."
              accent="coffee"
              onClick={() => setActivePage("locations")}
            />
            <ExecutiveKPICard
              label="Most Searched Property Keyword"
              value={
                loading
                  ? "…"
                  : mostSearchedKeyword?.avg_monthly_searches != null
                  ? `${Math.round(mostSearchedKeyword.avg_monthly_searches).toLocaleString()} / mo`
                  : "—"
              }
              subtitle={mostSearchedKeyword?.keyword || "Overall property search market"}
              tooltip="Highest average monthly search volume among valid generic property keywords (excludes branded terms). Click for 12-month history."
              accent="gold"
              onClick={() => mostSearchedKeyword && openKeyword(mostSearchedKeyword.keyword_id)}
            />
            <ExecutiveKPICard
              label="Rising Search Terms"
              value={loading ? "…" : overview?.rising_keywords_count ?? "—"}
              subtitle="Growing generic property terms"
              tooltip="Non-competitor property keywords with +10% or higher observed-period growth."
              accent="pos"
              onClick={() => setActivePage("opportunities")}
            />
            <ExecutiveKPICard
              label="Declining Search Terms"
              value={loading ? "…" : overview?.declining_keywords_count ?? "—"}
              subtitle="Softening generic property terms"
              tooltip="Non-competitor property keywords with -10% or lower observed-period change."
              accent="neg"
              onClick={() => setActivePage("demand")}
            />
          </div>

          {/* Full-Width 12-Month Overall Historical Search Trends */}
          <div className="rounded-2xl border border-lux-border bg-white p-5 shadow-sm">
            <div className="mb-3 flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="font-serif text-base font-bold text-lux-coffee">
                  Overall 12-Month Search Trends
                </h2>
                <p className="text-[11px] text-lux-muted">
                  Average monthly searches per keyword across the selected market scope (missing months omitted, never zero-filled)
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="Filter trend by property category"
                  value={trendCategory}
                  onChange={(e) => setTrendCategory(e.target.value)}
                  className="h-8 rounded-lg border border-lux-border bg-lux-ivory/60 px-2.5 text-xs text-lux-ink focus:border-lux-gold focus:outline-none"
                >
                  <option value="">All Property Categories</option>
                  {uniqueCategories
                    .filter((c) => c !== "Competitor Branded")
                    .map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                </select>
                <select
                  aria-label="Filter trend by search scope"
                  value={trendAudience}
                  onChange={(e) => setTrendAudience(e.target.value as any)}
                  className="h-8 rounded-lg border border-lux-border bg-lux-ivory/60 px-2.5 text-xs text-lux-ink focus:border-lux-gold focus:outline-none"
                >
                  <option value="all">All Property Searches</option>
                  <option value="city_wide">City-Wide Chennai Only</option>
                  <option value="corridor_specific">Corridor-Specific Only</option>
                </select>
              </div>
            </div>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={(filteredTrendPoints.length > 0 ? filteredTrendPoints : overview?.monthly_trends || []).map(
                    (pt: any) => ({ ...pt, label: formatPeriodLabel(pt.search_period) })
                  )}
                  margin={{ top: 10, right: 18, left: 0, bottom: 4 }}
                >
                  <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" />
                  <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#64748B" }} width={46} />
                  <Tooltip
                    contentStyle={{ borderRadius: "10px", borderColor: "#E7E2D9", fontSize: "12px" }}
                  />
                  <Line
                    type="monotone"
                    dataKey="avg_monthly_searches"
                    name="Avg Searches / Keyword"
                    stroke="#493629"
                    strokeWidth={2.5}
                    dot={{ r: 3.5, fill: "#B69A65", stroke: "#493629", strokeWidth: 1.5 }}
                    activeDot={{ r: 6, fill: "#B69A65" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Top 10 Most Searched Property Keywords + Property Category Analysis */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="overflow-x-auto rounded-2xl border border-lux-border bg-white shadow-sm lg:col-span-7">
              <div className="border-b border-lux-border px-5 py-3.5">
                <h2 className="font-serif text-base font-bold text-lux-coffee">
                  Top 10 Most Searched Property Keywords
                </h2>
                <p className="text-[11px] text-lux-muted">
                  Overall valid generic property searches (click any keyword for 12-month history)
                </p>
              </div>
              <table className="min-w-full divide-y divide-lux-border text-left text-xs">
                <thead className="bg-lux-ivory text-[10px] font-semibold uppercase tracking-wider text-lux-muted">
                  <tr>
                    <th className="px-4 py-2.5">#</th>
                    <th className="px-3 py-2.5">Keyword</th>
                    <th className="px-3 py-2.5 text-right">Avg / Mo</th>
                    <th className="px-3 py-2.5 text-right">Latest</th>
                    <th className="px-4 py-2.5 text-right">Growth</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lux-border/60 bg-white">
                  {topKeywords.map((kw, idx) => (
                    <tr
                      key={kw.keyword_id}
                      onClick={() => openKeyword(kw.keyword_id)}
                      className={`cursor-pointer transition hover:bg-lux-ivory/70 ${idx === 0 ? "bg-lux-gold-soft/50" : ""}`}
                    >
                      <td className="px-4 py-2 font-semibold text-lux-coffee tabular-nums">#{idx + 1}</td>
                      <td className="px-3 py-2 font-semibold text-lux-ink">{kw.keyword}</td>
                      <td className="px-3 py-2 text-right font-bold tabular-nums text-lux-coffee">
                        {Math.round(kw.avg_monthly_searches || 0).toLocaleString()}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-lux-ink">
                        {kw.latest_month_searches != null ? kw.latest_month_searches.toLocaleString() : "—"}
                      </td>
                      <td
                        className={`px-4 py-2 text-right font-semibold tabular-nums ${
                          kw.observed_period_growth_pct == null
                            ? "text-lux-muted"
                            : kw.observed_period_growth_pct > 0
                            ? "text-lux-pos"
                            : kw.observed_period_growth_pct < 0
                            ? "text-lux-neg"
                            : "text-lux-muted"
                        }`}
                      >
                        {kw.observed_period_growth_pct != null
                          ? `${kw.observed_period_growth_pct > 0 ? "+" : ""}${kw.observed_period_growth_pct}%`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="rounded-2xl border border-lux-border bg-white p-5 shadow-sm lg:col-span-5">
              <div className="mb-3">
                <h2 className="font-serif text-base font-bold text-lux-coffee">
                  Property Category Analysis
                </h2>
                <p className="text-[11px] text-lux-muted">
                  Average monthly searches per keyword (not total market demand)
                </p>
              </div>
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={categoryChartData} layout="vertical" margin={{ left: 6, right: 24 }}>
                    <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 10, fill: "#64748B" }} />
                    <YAxis dataKey="name" type="category" width={145} tick={{ fontSize: 10.5, fill: "#242424" }} />
                    <Tooltip
                      contentStyle={{ borderRadius: "10px", borderColor: "#E7E2D9", fontSize: "12px" }}
                      formatter={(val: any, _n: any, props: any) => [
                        `${Number(val).toLocaleString()} avg/kw (${props?.payload?.keywords ?? 0} tracked)`,
                        "Category Avg",
                      ]}
                    />
                    <Bar dataKey="avg" name="Avg Monthly Searches" fill="#493629" radius={[0, 6, 6, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Separate Rising & Declining Property Keywords (Competitor Terms Excluded) */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-2xl border border-lux-border bg-white p-5 shadow-sm">
              <div className="mb-3 flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-lux-pos" />
                <h2 className="font-serif text-base font-bold text-lux-coffee">
                  Top Rising Property Search Keywords
                </h2>
              </div>
              <div className="space-y-2">
                {(overview?.rising_keywords || []).slice(0, 5).map((k: any) => (
                  <button
                    key={k.keyword_id}
                    type="button"
                    onClick={() => openKeyword(k.keyword_id)}
                    className="flex w-full items-center justify-between gap-2 rounded-xl border border-lux-border bg-lux-ivory/50 px-3 py-2 text-left text-xs transition hover:border-lux-gold"
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-lux-ink">{k.keyword}</span>
                      <span className="ml-2 text-[10px] text-lux-muted">
                        {k.latest_avg_monthly_searches?.toLocaleString() ?? "—"} / mo
                      </span>
                    </div>
                    <span className="shrink-0 font-bold text-lux-pos tabular-nums">
                      +{k.observed_period_growth_pct}%
                    </span>
                  </button>
                ))}
              </div>
            </div>

            <div className="rounded-2xl border border-lux-border bg-white p-5 shadow-sm">
              <div className="mb-3 flex items-center gap-2">
                <TrendingDown className="h-4 w-4 text-lux-neg" />
                <h2 className="font-serif text-base font-bold text-lux-coffee">
                  Top Declining Property Search Keywords
                </h2>
              </div>
              <div className="space-y-2">
                {(overview?.declining_keywords || []).slice(0, 5).map((k: any) => (
                  <button
                    key={k.keyword_id}
                    type="button"
                    onClick={() => openKeyword(k.keyword_id)}
                    className="flex w-full items-center justify-between gap-2 rounded-xl border border-lux-border bg-lux-ivory/50 px-3 py-2 text-left text-xs transition hover:border-lux-gold"
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-lux-ink">{k.keyword}</span>
                      <span className="ml-2 text-[10px] text-lux-muted">
                        {k.latest_avg_monthly_searches?.toLocaleString() ?? "—"} / mo
                      </span>
                    </div>
                    <span className="shrink-0 font-bold text-lux-neg tabular-nums">
                      {k.observed_period_growth_pct}%
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* PAGE 2: LOCATION INTELLIGENCE (55% RADIUS MAP / 45% ANALYTICS) */}
      {activePage === "locations" && (
        <LocationIntelligenceWorkspace
          locations={locations}
          selectedLocationId={selectedLocationId}
          onSelectLocation={(id) => setSelectedLocationId(id)}
          locationData={locationData}
          loadingLocation={loadingLocation}
          onSelectKeyword={openKeyword}
        />
      )}

      {/* PAGE 3: CUSTOMER SEARCH DEMAND */}
      {/* PAGE 3: CUSTOMER SEARCH DEMAND */}
      {activePage === "demand" && (
        <div className="space-y-4">
          {/* Header Action Row with Status Tabs + Add Custom Keyword Button */}
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-1 rounded-xl border border-lux-border bg-white p-1 shadow-sm">
              {(
                [
                  { id: "", label: "All Keywords", count: allKeywords.length },
                  { id: "collected", label: "Collected", count: demandStatusCounts.collected },
                  { id: "unavailable", label: "Unavailable", count: demandStatusCounts.unavailable },
                  { id: "pending", label: "Pending", count: demandStatusCounts.pending },
                  { id: "failed", label: "Failed", count: demandStatusCounts.failed },
                ] as const
              ).map((tab) => {
                const active = demandStatus === tab.id;
                return (
                  <button
                    key={tab.id || "all"}
                    type="button"
                    onClick={() => {
                      setDemandStatus(tab.id);
                      setDemandPage(1);
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                      active
                        ? "bg-[#174B37] text-white shadow-sm"
                        : "text-slate-600 hover:bg-lux-ivory hover:text-[#174B37]"
                    }`}
                  >
                    <span>{tab.label}</span>
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] tabular-nums ${
                        active
                          ? "bg-white/20 text-white"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {tab.count}
                    </span>
                  </button>
                );
              })}
            </div>
            <button
              type="button"
              onClick={() => {
                setResearchPrefill("");
                setShowCustomResearch((v) => !v);
              }}
              className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-[#174B37] px-4 text-xs font-bold text-white shadow-sm transition hover:bg-[#174B37]/90"
            >
              <Plus className="h-4 w-4 text-[#B69A65]" />
              {showCustomResearch ? "Hide Custom Research" : "+ Add Custom Keyword"}
            </button>
          </div>

          {showCustomResearch && (
            <CustomKeywordResearchPanel
              key={researchPrefill || "blank"}
              locations={locations}
              categories={uniqueCategories}
              initialKeywords={researchPrefill}
              onClose={() => {
                setShowCustomResearch(false);
                setResearchPrefill("");
              }}
              onSaved={() => {
                loadData();
              }}
            />
          )}

          {bulkModal && (
            <BulkResearchModal
              title={bulkModal.title}
              keywords={bulkModal.keywords}
              onClose={() => setBulkModal(null)}
              onComplete={() => {
                setSelectedKwIds(new Set());
                loadData();
              }}
            />
          )}

          {/* Compact Bulk Research Actions Bar */}
          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-lux-border bg-white px-3.5 py-2 text-xs shadow-sm">
            <span className="font-semibold text-slate-600">
              {selectedKwIds.size > 0
                ? `${selectedKwIds.size} selected:`
                : "Bulk Research:"}
            </span>
            <button
              type="button"
              disabled={selectedKwIds.size === 0}
              onClick={() =>
                setBulkModal({
                  title: "Research Selected Keywords",
                  keywords: allKeywords.filter((k) => selectedKwIds.has(k.id)),
                })
              }
              className="rounded-lg bg-[#174B37] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#174B37]/90 disabled:opacity-40"
            >
              Research Selected ({selectedKwIds.size})
            </button>
            <button
              type="button"
              disabled={demandStatusCounts.unavailable === 0}
              onClick={() =>
                setBulkModal({
                  title: "Research All Unavailable Keywords",
                  keywords: allKeywords.filter((k) => k.collection_status === "unavailable"),
                })
              }
              className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-semibold text-amber-900 transition hover:bg-amber-100 disabled:opacity-40"
            >
              Research All Unavailable ({demandStatusCounts.unavailable})
            </button>
            <button
              type="button"
              disabled={demandStatusCounts.pending === 0}
              onClick={() =>
                setBulkModal({
                  title: "Research All Pending Keywords",
                  keywords: allKeywords.filter((k) => k.collection_status === "pending"),
                })
              }
              className="rounded-lg border border-lux-border bg-white px-2.5 py-1 text-[11px] font-semibold text-slate-700 transition hover:bg-lux-ivory disabled:opacity-40"
            >
              Research All Pending ({demandStatusCounts.pending})
            </button>
            <button
              type="button"
              disabled={demandStatusCounts.stale === 0}
              onClick={() =>
                setBulkModal({
                  title: "Refresh Stale Keywords",
                  keywords: allKeywords.filter((k) => k.collection_status === "stale"),
                })
              }
              className="rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1 text-[11px] font-semibold text-sky-800 transition hover:bg-sky-100 disabled:opacity-40"
            >
              Refresh Stale ({demandStatusCounts.stale})
            </button>
            {selectedKwIds.size > 0 && (
              <button
                type="button"
                onClick={() => setSelectedKwIds(new Set())}
                className="ml-auto text-[11px] font-medium text-slate-500 hover:text-[#174B37]"
              >
                Clear selection
              </button>
            )}
          </div>

          {/* Filters Bar */}
          <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-lux-border bg-white p-3.5 shadow-sm">
            <div className="relative min-w-[180px] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-lux-muted" />
              <input
                type="text"
                value={demandSearch}
                onChange={(e) => {
                  setDemandSearch(e.target.value);
                  setDemandPage(1);
                }}
                placeholder="Search property keywords..."
                className="h-8 w-full rounded-lg border border-lux-border bg-lux-ivory/50 pl-8 pr-3 text-xs focus:border-[#B69A65] focus:bg-white focus:outline-none"
              />
            </div>
            <select
              value={demandLocation}
              onChange={(e) => {
                setDemandLocation(e.target.value);
                setDemandPage(1);
              }}
              aria-label="Filter by location"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="">All Locations</option>
              <option value="city_wide">Chennai (City-Wide)</option>
              {locations.map((l) => (
                <option key={l.location_id} value={String(l.location_id)}>
                  {l.location_name}
                </option>
              ))}
            </select>
            <select
              value={demandAudience}
              onChange={(e) => {
                setDemandAudience(e.target.value);
                setDemandPage(1);
              }}
              aria-label="Filter by search audience"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="">All Audiences</option>
              <option value="geoTargetConstants/1007809">Chennai City</option>
              <option value="geoTargetConstants/20469">Tamil Nadu State</option>
              <option value="geoTargetConstants/2356">India</option>
            </select>
            <select
              value={demandCategory}
              onChange={(e) => {
                setDemandCategory(e.target.value);
                setDemandPage(1);
              }}
              aria-label="Filter by property category"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="">All Categories</option>
              {uniqueCategories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              value={demandSource}
              onChange={(e) => {
                setDemandSource(e.target.value as "" | "existing" | "custom");
                setDemandPage(1);
              }}
              aria-label="Filter by keyword source"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="">All Sources</option>
              <option value="existing">Existing</option>
              <option value="custom">Custom</option>
            </select>
            <select
              value={demandStatus}
              onChange={(e) => {
                setDemandStatus(
                  e.target.value as
                    | ""
                    | "collected"
                    | "unavailable"
                    | "pending"
                    | "stale"
                    | "failed"
                );
                setDemandPage(1);
              }}
              aria-label="Filter by collection status"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="">All Statuses</option>
              <option value="collected">Collected ({demandStatusCounts.collected})</option>
              <option value="unavailable">Unavailable ({demandStatusCounts.unavailable})</option>
              <option value="pending">Pending ({demandStatusCounts.pending})</option>
              <option value="stale">Stale ({demandStatusCounts.stale})</option>
              <option value="failed">Failed ({demandStatusCounts.failed})</option>
            </select>
            <select
              value={demandSortBy}
              onChange={(e) =>
                setDemandSortBy(
                  e.target.value as "avg_volume" | "latest_volume" | "growth" | "keyword"
                )
              }
              aria-label="Sort keywords"
              className="h-8 rounded-lg border border-lux-border bg-white px-2 text-xs text-lux-ink focus:border-[#B69A65] focus:outline-none"
            >
              <option value="avg_volume">Sort: Highest Avg/Mo</option>
              <option value="latest_volume">Sort: Highest Latest/Mo</option>
              <option value="growth">Sort: Highest Growth %</option>
              <option value="keyword">Sort: A–Z</option>
            </select>
            {(demandSearch ||
              demandCategory ||
              demandIntent ||
              demandLocation ||
              demandAudience ||
              demandSource ||
              demandStatus) && (
              <button
                type="button"
                onClick={() => {
                  setDemandSearch("");
                  setDemandCategory("");
                  setDemandIntent("");
                  setDemandLocation("");
                  setDemandAudience("");
                  setDemandSource("");
                  setDemandStatus("collected");
                  setDemandSortBy("avg_volume");
                  setDemandPage(1);
                }}
                className="h-8 rounded-lg border border-lux-border px-3 text-xs font-semibold text-[#174B37] hover:bg-lux-ivory"
              >
                Reset
              </button>
            )}
          </div>

          <div className="overflow-x-auto rounded-2xl border border-lux-border bg-white shadow-sm">
            <table className="min-w-full divide-y divide-lux-border text-left text-xs">
              <thead className="bg-lux-ivory text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      aria-label="Select all keywords on page"
                      checked={
                        demandPaged.length > 0 &&
                        demandPaged.every((k) => selectedKwIds.has(k.id))
                      }
                      onChange={(e) => {
                        setSelectedKwIds((prev) => {
                          const next = new Set(prev);
                          if (e.target.checked) {
                            demandPaged.forEach((k) => next.add(k.id));
                          } else {
                            demandPaged.forEach((k) => next.delete(k.id));
                          }
                          return next;
                        });
                      }}
                      className="h-3.5 w-3.5 rounded accent-[#174B37]"
                    />
                  </th>
                  <th className="px-2 py-3 text-center">#</th>
                  <th className="px-3 py-3">Search Keyword</th>
                  <th className="px-2.5 py-3">Property Category</th>
                  <th className="px-2.5 py-3">Location / Scope</th>
                  <th className="px-2.5 py-3 text-right">Avg / Mo</th>
                  <th className="px-2.5 py-3 text-right">Latest / Mo</th>
                  <th className="px-2.5 py-3 text-right">Growth</th>
                  <th className="px-2.5 py-3">Ad Comp.</th>
                  <th className="px-3 py-3 text-center">Status / Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-lux-border/60 bg-white">
                {demandPaged.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="px-4 py-8 text-center text-slate-500">
                      No keywords match the current status tab and filters.
                    </td>
                  </tr>
                ) : (
                  demandPaged.map((kw, idx) => {
                    const rankNum = (Math.min(demandPage, demandTotalPages) - 1) * DEMAND_PAGE_SIZE + idx + 1;
                    const isCustom = (kw.description || "").toLowerCase().includes("custom keyword");
                    const stKey = kw.collection_status || "pending";
                    const stMeta = STATUS_META[stKey] || STATUS_META.pending;
                    const avgVal = kw.avg_monthly_searches;
                    const growthVal = kw.observed_period_growth_pct;
                    return (
                      <tr
                        key={kw.id}
                        onClick={() => openKeyword(kw.id)}
                        className="cursor-pointer transition hover:bg-lux-ivory/60"
                      >
                        <td
                          className="px-3 py-2.5 text-center"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="checkbox"
                            aria-label={`Select ${kw.keyword}`}
                            checked={selectedKwIds.has(kw.id)}
                            onChange={() =>
                              setSelectedKwIds((prev) => {
                                const next = new Set(prev);
                                if (next.has(kw.id)) next.delete(kw.id);
                                else next.add(kw.id);
                                return next;
                              })
                            }
                            className="h-3.5 w-3.5 rounded accent-[#174B37]"
                          />
                        </td>
                        <td className="px-2 py-2.5 text-center font-semibold tabular-nums text-slate-500">
                          {stKey === "collected" ? rankNum : "—"}
                        </td>
                        <td className="px-3 py-2.5 font-semibold text-[#242424]">
                          {kw.keyword}
                          {isCustom && (
                            <span className="ml-1.5 rounded bg-[#B69A65]/20 px-1.5 py-0.5 text-[9px] font-bold text-[#493629]">
                              Custom
                            </span>
                          )}
                        </td>
                        <td className="px-2.5 py-2.5 text-slate-500">{kw.category}</td>
                        <td className="px-2.5 py-2.5 text-[#242424]">
                          {kw.location_name || "Chennai (City-Wide)"}
                        </td>
                        <td className="px-2.5 py-2.5 text-right font-bold tabular-nums text-[#174B37]">
                          {avgVal !== null && avgVal !== undefined
                            ? Math.round(avgVal).toLocaleString()
                            : "—"}
                        </td>
                        <td className="px-2.5 py-2.5 text-right tabular-nums text-[#242424]">
                          {kw.latest_search_volume !== null && kw.latest_search_volume !== undefined
                            ? kw.latest_search_volume.toLocaleString()
                            : "—"}
                        </td>
                        <td
                          className={`px-2.5 py-2.5 text-right font-semibold tabular-nums ${
                            growthVal === null || growthVal === undefined
                              ? "text-slate-400"
                              : growthVal > 0
                              ? "text-emerald-700"
                              : growthVal < 0
                              ? "text-rose-600"
                              : "text-slate-500"
                          }`}
                        >
                          {growthVal !== null && growthVal !== undefined
                            ? `${growthVal > 0 ? "+" : ""}${growthVal}%`
                            : "—"}
                        </td>
                        <td className="px-2.5 py-2.5 text-[11px] text-slate-500">
                          {kw.latest_competition_level || "Not Reported"}
                        </td>
                        <td className="px-3 py-2.5 text-center">
                          <div className="flex items-center justify-center gap-1.5">
                            <span
                              title={stMeta.tooltip}
                              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${stMeta.badgeClass}`}
                            >
                              {stMeta.label}
                            </span>
                            {stKey === "unavailable" && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setResearchPrefill(kw.keyword);
                                  setShowCustomResearch(true);
                                  window.scrollTo({ top: 0, behavior: "smooth" });
                                }}
                                title="Open Custom Keyword Research panel (requires admin confirmation before any live API request)"
                                className="rounded-md border border-[#B69A65]/60 bg-white px-1.5 py-0.5 text-[9.5px] font-semibold text-[#174B37] transition hover:bg-[#B69A65]/15"
                              >
                                Research Again
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>

            {/* Pagination Footer */}
            {demandTotalPages > 1 && (
              <div className="flex items-center justify-between border-t border-lux-border bg-lux-ivory/40 px-4 py-2.5 text-xs text-slate-600">
                <span>
                  Page <strong>{Math.min(demandPage, demandTotalPages)}</strong> of{" "}
                  <strong>{demandTotalPages}</strong>
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={demandPage <= 1}
                    onClick={() => setDemandPage((p) => Math.max(1, p - 1))}
                    className="rounded-lg border border-lux-border bg-white px-2.5 py-1 text-xs font-semibold text-[#174B37] hover:bg-lux-ivory disabled:opacity-45"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={demandPage >= demandTotalPages}
                    onClick={() => setDemandPage((p) => Math.min(demandTotalPages, p + 1))}
                    className="rounded-lg border border-lux-border bg-white px-2.5 py-1 text-xs font-semibold text-[#174B37] hover:bg-lux-ivory disabled:opacity-45"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* PAGE 4: COMPETITOR & BRAND INTELLIGENCE */}
      {activePage === "competitors" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-lux-gold/50 bg-lux-gold-soft/60 px-4 py-2.5 text-xs text-lux-coffee">
            {competitors?.disclaimer}
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="rounded-2xl border border-lux-border bg-white p-5 shadow-sm lg:col-span-5">
              <h2 className="font-serif text-base font-bold text-lux-coffee">
                Branded Search Comparison
              </h2>
              <p className="mb-3 text-[11px] text-lux-muted">
                Latest month total branded searches (Google Ads)
              </p>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={compChartData} layout="vertical" margin={{ left: 10, right: 16 }}>
                    <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 10, fill: "#64748B" }} />
                    <YAxis dataKey="name" type="category" width={110} tick={{ fontSize: 11, fill: "#242424" }} />
                    <Tooltip contentStyle={{ borderRadius: "10px", borderColor: "#E7E2D9", fontSize: "12px" }} />
                    <Bar dataKey="volume" name="Branded Searches" fill="#493629" radius={[0, 6, 6, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="overflow-x-auto rounded-2xl border border-lux-border bg-white shadow-sm lg:col-span-7">
              <table className="min-w-full divide-y divide-lux-border text-left text-xs">
                <thead className="bg-lux-ivory text-[10px] font-semibold uppercase tracking-wider text-lux-muted">
                  <tr>
                    <th className="px-4 py-3">Brand</th>
                    <th className="px-3 py-3 text-right">Calc. Avg / Mo</th>
                    <th className="px-3 py-3 text-right">Latest Total</th>
                    <th className="px-3 py-3 text-right">Obs. Growth</th>
                    <th className="px-4 py-3">Ad Competition</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-lux-border/60">
                  {(competitors?.brands || []).map((b) => (
                    <tr
                      key={b.name}
                      className={b.is_own_brand ? "bg-lux-gold-soft/75 font-semibold" : "bg-white"}
                    >
                      <td className="px-4 py-2.5 text-lux-coffee">
                        {b.name}
                        {b.is_own_brand && (
                          <span className="ml-2 rounded-full bg-lux-gold px-2 py-0.5 text-[9px] font-bold text-white">
                            StepsStone
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-lux-ink">
                        {b.calculated_avg_monthly_searches != null
                          ? Math.round(b.calculated_avg_monthly_searches).toLocaleString()
                          : "Unavailable"}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-lux-coffee">
                        {b.latest_period_total_searches != null
                          ? b.latest_period_total_searches.toLocaleString()
                          : "—"}
                      </td>
                      <td
                        className={`px-3 py-2.5 text-right tabular-nums font-semibold ${
                          b.observed_period_growth_pct == null
                            ? "text-lux-muted"
                            : b.observed_period_growth_pct > 0
                            ? "text-lux-pos"
                            : "text-lux-neg"
                        }`}
                      >
                        {b.observed_period_growth_pct != null
                          ? `${b.observed_period_growth_pct > 0 ? "+" : ""}${b.observed_period_growth_pct}%`
                          : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-lux-muted">
                        {b.advertising_competition || "Not Reported"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {ownBrand && (
            <div className="rounded-2xl border border-lux-border bg-white p-4 text-xs text-lux-muted shadow-sm">
              <strong className="text-lux-coffee">Note on StepsStone Brand Visibility:</strong>{" "}
              {competitors?.own_brand_summary?.note}
            </div>
          )}
        </div>
      )}

      {/* PAGE 5: BUSINESS OPPORTUNITIES */}
      {activePage === "opportunities" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {(insights?.advertising_opportunities || []).slice(0, 6).map((op: any, idx: number) => (
            <BusinessInsightCard
              key={idx}
              title={op.keyword}
              scope={op.location_name}
              supportingKeywords={[op.category, `${op.competition_level || "Unreported"} Ad Competition`]}
              volumeLabel={`${Math.round(op.mean_monthly_searches || 0).toLocaleString()} avg monthly searches`}
              trendLabel={op.trend_direction}
              implication={
                op.competition_level === "LOW"
                  ? "Meaningful search interest paired with lower paid Google Ads bidding competition."
                  : "Consistent buyer search activity worth evaluating for targeted marketing campaigns."
              }
              department="Digital Marketing & Sales"
              nextAction="Review landing page relevance and evaluate targeted search campaign messaging."
              limitation="Google Ads competition reflects paid auction intensity, not organic SEO difficulty or confirmed sales."
            />
          ))}
        </div>
      )}

      {/* PAGE 6: MANAGEMENT REPORTS */}
      {activePage === "reports" && (
        <ManagementReportsView
          overview={overview}
          locations={locations}
          categories={uniqueCategories}
        />
      )}

      <KeywordDetailDrawer
        detail={keywordDetail}
        loading={loadingDetail}
        onClose={() => {
          setKeywordDetail(null);
          setLoadingDetail(false);
        }}
      />
    </div>
  );
};
