import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Clock,
  Database,
  FileText,
  KeyRound,
  MapPin,
  RefreshCw,
} from "lucide-react";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type {
  GoogleAdsStatusResponse,
  KeywordDetailResponse,
  KeywordMetricRead,
  KeywordRead,
  SearchLocationSummaryRead,
  SearchReportRead,
  SearchSummaryResponse,
} from "../../types/searchIntelligence";
import { AiReportsPanel } from "./AiReportsPanel";
import { GoogleAdsResearchPanel } from "./GoogleAdsResearchPanel";
import { KeywordDetailDrawer } from "./KeywordDetailDrawer";
import { KeywordIntelligencePanel } from "./KeywordIntelligencePanel";
import { KeywordLocationRelationshipPanel } from "./KeywordLocationRelationshipPanel";
import { LocationComparisonPanel } from "./LocationComparisonPanel";
import { PropertySearchTrendsChart } from "./PropertySearchTrendsChart";
import { SearchOverviewCards } from "./SearchOverviewCards";
import { SmartInsightsPanel } from "./SmartInsightsPanel";
import {
  NA_LABEL,
  analyzeDatasetProvenance,
  buildKeywordLocationRelationships,
  formatTimestamp,
} from "./keywordAnalyticsUtils";

type DetailTab = "keywords" | "locations" | "reports";

export const SearchIntelligenceView: React.FC = () => {
  const detailSectionRef = useRef<HTMLElement | null>(null);

  const [summary, setSummary] = useState<SearchSummaryResponse | null>(null);
  const [googleAdsStatus, setGoogleAdsStatus] = useState<GoogleAdsStatusResponse | null>(null);
  const [locations, setLocations] = useState<SearchLocationSummaryRead[]>([]);
  const [allKeywords, setAllKeywords] = useState<KeywordRead[]>([]);
  const [allMetrics, setAllMetrics] = useState<KeywordMetricRead[]>([]);
  const [reports, setReports] = useState<SearchReportRead[]>([]);
  const [latestReport, setLatestReport] = useState<SearchReportRead | null>(null);
  const [selectedReport, setSelectedReport] = useState<SearchReportRead | null>(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);

  const [selectedLocationId, setSelectedLocationId] = useState<string>("");

  const [showDetailedData, setShowDetailedData] = useState(false);
  const [detailTab, setDetailTab] = useState<DetailTab>("keywords");
  const [isActiveFilter, setIsActiveFilter] = useState<string>("");

  const [loadingOverview, setLoadingOverview] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [keywordDetail, setKeywordDetail] = useState<KeywordDetailResponse | null>(null);
  const [loadingKeywordDetail, setLoadingKeywordDetail] = useState(false);

  const loadDashboardData = useCallback(async () => {
    setLoadingOverview(true);
    setErrorBanner(null);
    try {
      const [sumRes, adsStatusRes, locRes, latestRep, reportsRes, kwRes, metricRes] =
        await Promise.all([
          searchIntelligenceClient.getSummary(),
          searchIntelligenceClient.getGoogleAdsStatus().catch(() => null),
          searchIntelligenceClient.listLocations(),
          searchIntelligenceClient.getLatestReport(),
          searchIntelligenceClient.listReports(1, 20),
          searchIntelligenceClient.listKeywords({
            q: "",
            category: "",
            location_id: "",
            is_active: "",
            page: 1,
            page_size: 100,
          }),
          searchIntelligenceClient.listMetrics({
            q: "",
            location_id: "",
            source_type: "",
            page: 1,
            page_size: 100,
          }),
        ]);
      setSummary(sumRes);
      setGoogleAdsStatus(adsStatusRes);
      setLocations(locRes);
      setLatestReport(latestRep);
      setReports(reportsRes.items);
      setAllKeywords(kwRes.items);
      setAllMetrics(metricRes.items);
      setLastRefreshedAt(new Date().toISOString());
    } catch (err) {
      setErrorBanner(
        err instanceof Error ? err.message : "Failed to load Property Market Intelligence data."
      );
    } finally {
      setLoadingOverview(false);
    }
  }, []);

  useEffect(() => {
    loadDashboardData();
  }, [loadDashboardData]);

  const keywordMap = useMemo(() => {
    const map = new Map<number, KeywordRead>();
    for (const kw of allKeywords) map.set(kw.id, kw);
    return map;
  }, [allKeywords]);

  const provenance = useMemo(
    () => analyzeDatasetProvenance(allMetrics, summary?.source_breakdown),
    [allMetrics, summary]
  );

  const pairInsights = useMemo(
    () => buildKeywordLocationRelationships(allMetrics, keywordMap),
    [allMetrics, keywordMap]
  );

  const handleSelectKeyword = async (keywordId: number) => {
    setLoadingKeywordDetail(true);
    setKeywordDetail(null);
    try {
      const detail = await searchIntelligenceClient.getKeywordDetail(keywordId);
      setKeywordDetail(detail);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load keyword detail.");
    } finally {
      setLoadingKeywordDetail(false);
    }
  };

  const handleCreateKeyword = async (payload: {
    keyword: string;
    category: string;
    location_id?: number | null;
  }) => {
    await searchIntelligenceClient.createKeyword(payload);
    await loadDashboardData();
  };

  const handleToggleKeywordActive = async (kw: KeywordRead) => {
    await searchIntelligenceClient.updateKeyword(kw.id, { is_active: !kw.is_active });
    await loadDashboardData();
  };

  const handleUpdateKeywordLocation = async (keywordId: number, locationId: number | null) => {
    await searchIntelligenceClient.updateKeyword(keywordId, { location_id: locationId });
    await loadDashboardData();
  };

  const handleSelectReport = async (reportId: number) => {
    try {
      const rep = await searchIntelligenceClient.getReport(reportId);
      setSelectedReport(rep);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to load report.");
    }
  };

  const handleOpenAiReport = () => {
    setShowDetailedData(true);
    setDetailTab("reports");
    window.setTimeout(() => {
      detailSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 60);
  };

  const dataLastUpdated =
    latestReport?.generated_at || provenance.latestCollectedAt || lastRefreshedAt;

  const detailTabs: {
    id: DetailTab;
    label: string;
    count?: number;
    icon: React.ComponentType<{ className?: string }>;
  }[] = [
    { id: "keywords", label: "Configured Keywords", count: allKeywords.length, icon: KeyRound },
    { id: "locations", label: "Monitored Locations", count: locations.length, icon: MapPin },
    ...(reports.length > 0
      ? [{ id: "reports" as DetailTab, label: "AI Reports", count: reports.length, icon: FileText }]
      : []),
  ];

  return (
    <div className="space-y-6">
      {errorBanner && (
        <div className="flex items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{errorBanner}</span>
          </div>
          <button
            type="button"
            onClick={() => setErrorBanner(null)}
            className="underline opacity-75 hover:opacity-100"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Section 1: Market Overview */}
      <section className="space-y-4">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-900">
              Property Market Intelligence
            </h1>
            <p className="mt-0.5 text-sm text-slate-600">
              Understand property search trends and discover promising locations across Chennai.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
              <Clock className="h-3.5 w-3.5" />
              Checked {formatTimestamp(dataLastUpdated)}
            </span>
            <button
              type="button"
              onClick={loadDashboardData}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingOverview ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        <SearchOverviewCards
          summary={summary}
          locations={locations}
          provenance={provenance}
          googleAdsStatus={googleAdsStatus}
          loading={loadingOverview}
        />
      </section>

      {/* Section 1b: Google Ads REST API v26 Keyword Research */}
      <GoogleAdsResearchPanel
        status={googleAdsStatus}
        locations={locations}
        onPersisted={loadDashboardData}
      />

      {/* Section 2: Property Search Trends */}
      <PropertySearchTrendsChart metrics={allMetrics} loading={loadingOverview} />

      {/* Section 3: Chennai Location Opportunities */}
      <LocationComparisonPanel
        locations={locations}
        keywords={allKeywords}
        pairInsights={pairInsights}
        selectedLocationId={selectedLocationId}
        onSelectLocationFilter={setSelectedLocationId}
        loading={loadingOverview}
      />

      {/* Section 4: Keyword + Location Analysis */}
      <KeywordLocationRelationshipPanel
        keywords={allKeywords}
        pairs={pairInsights}
        locations={locations}
        selectedLocationId={selectedLocationId}
        onLocationChange={setSelectedLocationId}
        loading={loadingOverview}
        onSelectKeyword={handleSelectKeyword}
      />

      {/* Section 5: Market Insights */}
      <SmartInsightsPanel
        report={latestReport}
        locations={locations}
        pairInsights={pairInsights}
        provenance={provenance}
        loading={loadingOverview}
        onOpenAiReport={handleOpenAiReport}
      />

      {/* Section 6: Detailed Search Data (Configured Keywords & Locations) */}
      <section
        ref={detailSectionRef}
        className="rounded-xl border border-slate-200 bg-white shadow-sm"
      >
        <button
          type="button"
          onClick={() => setShowDetailedData((v) => !v)}
          aria-expanded={showDetailedData}
          className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left transition hover:bg-slate-50/70"
        >
          <div className="flex items-center gap-2.5">
            <Database className="h-4 w-4 text-slate-600" />
            <div>
              <h2 className="text-sm font-bold text-slate-900">Detailed Search Data</h2>
              <p className="text-xs text-slate-500">
                View and manage {allKeywords.length} configured property keywords and{" "}
                {locations.length} monitored Chennai locations.
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700">
            <span>{showDetailedData ? "Hide Details" : "Show Details"}</span>
            {showDetailedData ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </span>
        </button>

        {showDetailedData && (
          <div className="border-t border-slate-200">
            <nav
              aria-label="Detailed Search Data tabs"
              className="flex flex-wrap gap-1 border-b border-slate-200 bg-slate-50/60 px-5 sm:gap-4"
            >
              {detailTabs.map((tab) => {
                const Icon = tab.icon;
                const active = detailTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setDetailTab(tab.id)}
                    className={`inline-flex items-center gap-1.5 border-b-2 px-2 py-3 text-xs font-semibold transition ${
                      active
                        ? "border-brand-600 text-brand-700"
                        : "border-transparent text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{tab.label}</span>
                    {tab.count !== undefined && (
                      <span className="rounded-full bg-white px-1.5 py-0.5 text-[10px] font-bold text-slate-600 ring-1 ring-slate-200">
                        {tab.count}
                      </span>
                    )}
                  </button>
                );
              })}
            </nav>

            <div className="p-5">
              {detailTab === "keywords" && (
                <KeywordIntelligencePanel
                  keywords={allKeywords}
                  filteredMetrics={allMetrics}
                  pairInsights={pairInsights}
                  hasNarrowMetricFilter={false}
                  locations={locations}
                  loading={loadingOverview}
                  isActiveFilter={isActiveFilter}
                  onIsActiveFilterChange={setIsActiveFilter}
                  onSelectKeyword={handleSelectKeyword}
                  onCreateKeyword={handleCreateKeyword}
                  onToggleKeywordActive={handleToggleKeywordActive}
                  onUpdateKeywordLocation={handleUpdateKeywordLocation}
                />
              )}

              {detailTab === "locations" && (
                <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
                  <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                    <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      <tr>
                        <th className="px-4 py-3">Location</th>
                        <th className="px-3 py-3">District</th>
                        <th className="px-3 py-3">Corridor</th>
                        <th className="px-3 py-3 text-right">Assigned Keywords</th>
                        <th className="px-3 py-3 text-right">Live Records</th>
                        <th className="px-4 py-3">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {locations.map((loc) => (
                        <tr key={loc.location_id}>
                          <td className="px-4 py-3 font-semibold text-slate-900">
                            {loc.location_name}
                          </td>
                          <td className="px-3 py-3 text-slate-700">{loc.district || NA_LABEL}</td>
                          <td className="px-3 py-3 text-slate-700">{loc.corridor || NA_LABEL}</td>
                          <td className="px-3 py-3 text-right tabular-nums text-slate-800">
                            {loc.tracked_keyword_count}
                          </td>
                          <td className="px-3 py-3 text-right tabular-nums text-slate-800">
                            {loc.metric_record_count}
                          </td>
                          <td className="px-4 py-3 text-slate-600">
                            {loc.metric_record_count > 0
                              ? "Live Data Available"
                              : "Awaiting live search data."}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {detailTab === "reports" && reports.length > 0 && (
                <AiReportsPanel
                  latestReport={latestReport}
                  reports={reports}
                  selectedReport={selectedReport}
                  loading={loadingOverview}
                  onSelectReport={handleSelectReport}
                />
              )}
            </div>
          </div>
        )}
      </section>

      <KeywordDetailDrawer
        detail={keywordDetail}
        loading={loadingKeywordDetail}
        onClose={() => {
          setKeywordDetail(null);
          setLoadingKeywordDetail(false);
        }}
      />
    </div>
  );
};
