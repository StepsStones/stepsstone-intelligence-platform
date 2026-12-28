import type {
  GoogleAdsHistoricalMetricsResponse,
  GoogleAdsKeywordIdeasResponse,
  GoogleAdsStatusResponse,
  KeywordDetailResponse,
  KeywordFilters,
  KeywordRead,
  KeywordResearchRunRead,
  MetricFilters,
  PaginatedKeywordsResponse,
  PaginatedMetricsResponse,
  PaginatedReportsResponse,
  PaginatedRunsResponse,
  SearchAnalysisRunResponse,
  SearchLocationSummaryRead,
  SearchReportRead,
  SearchSummaryResponse,
} from "../types/searchIntelligence";

const API_BASE =
  (import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1") +
  "/search-intelligence";

async function searchRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {};
  if (!(init?.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...headers,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body: unknown = await res.json();
      if (body && typeof body === "object" && "detail" in body) {
        const rawDetail = (body as { detail: unknown }).detail;
        detail = typeof rawDetail === "string" ? rawDetail : JSON.stringify(rawDetail);
      }
    } catch {
      // Ignore non-JSON error payloads
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const searchIntelligenceClient = {
  getSummary: () => searchRequest<SearchSummaryResponse>("/summary"),

  listKeywords: (filters: KeywordFilters) => {
    const params = new URLSearchParams();
    if (filters.q.trim()) params.set("q", filters.q.trim());
    if (filters.category) params.set("category", filters.category);
    if (filters.location_id) params.set("location_id", filters.location_id);
    if (filters.is_active) params.set("is_active", filters.is_active);
    params.set("page", String(filters.page));
    params.set("page_size", String(filters.page_size));
    return searchRequest<PaginatedKeywordsResponse>(`/keywords?${params.toString()}`);
  },

  getKeywordDetail: (keywordId: number) =>
    searchRequest<KeywordDetailResponse>(`/keywords/${keywordId}`),

  createKeyword: (payload: {
    keyword: string;
    category: string;
    description?: string;
    location_id?: number | null;
  }) =>
    searchRequest<KeywordRead>("/keywords", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateKeyword: (
    keywordId: number,
    payload: { is_active?: boolean; category?: string; location_id?: number | null }
  ) =>
    searchRequest<KeywordRead>(`/keywords/${keywordId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listLocations: () => searchRequest<SearchLocationSummaryRead[]>("/locations"),

  getLocationKeywordRanking: (locationId: number) =>
    searchRequest<Record<string, any>>(`/locations/${locationId}/keywords`),

  listMetrics: (filters: MetricFilters) => {
    const params = new URLSearchParams();
    if (filters.q.trim()) params.set("q", filters.q.trim());
    if (filters.location_id) params.set("location_id", filters.location_id);
    if (filters.source_type) params.set("source_type", filters.source_type);
    if (filters.search_period) params.set("search_period", filters.search_period);
    params.set("page", String(filters.page));
    params.set("page_size", String(filters.page_size));
    return searchRequest<PaginatedMetricsResponse>(`/metrics?${params.toString()}`);
  },

  getLatestReport: () => searchRequest<SearchReportRead | null>("/reports/latest"),

  listReports: (page = 1, pageSize = 10) =>
    searchRequest<PaginatedReportsResponse>(`/reports?page=${page}&page_size=${pageSize}`),

  getReport: (reportId: number) => searchRequest<SearchReportRead>(`/reports/${reportId}`),

  listResearchRuns: (page = 1, pageSize = 15) =>
    searchRequest<PaginatedRunsResponse>(`/research/runs?page=${page}&page_size=${pageSize}`),

  getResearchRun: (runId: number) =>
    searchRequest<KeywordResearchRunRead>(`/research/runs/${runId}`),

  startResearch: (payload: {
    trigger_type?: string;
    location_names?: string[];
    include_google_ads?: boolean;
    include_google_trends?: boolean;
    idempotency_key?: string;
    background?: boolean;
  }) =>
    searchRequest<KeywordResearchRunRead>("/research/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  runAnalysis: (payload: {
    research_run_id?: number;
    analysis_period?: string;
  }) =>
    searchRequest<SearchAnalysisRunResponse>("/analysis/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getGoogleAdsStatus: () =>
    searchRequest<GoogleAdsStatusResponse>("/google-ads/status"),

  generateGoogleAdsKeywordIdeas: (payload: {
    keywords: string[];
    location_id?: number | null;
    geo_target_constants?: string[];
    page_size?: number;
    page_token?: string | null;
    max_pages?: number;
    persist?: boolean;
  }) =>
    searchRequest<GoogleAdsKeywordIdeasResponse>("/google-ads/keyword-ideas", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getGoogleAdsHistoricalMetrics: (payload: {
    keywords: string[];
    location_id?: number | null;
    geo_target_constants?: string[];
    persist?: boolean;
  }) =>
    searchRequest<GoogleAdsHistoricalMetricsResponse>("/google-ads/historical-metrics", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getExecutiveOverview: () =>
    searchRequest<Record<string, any>>("/analytics/overview"),

  getFilteredTrends: (params: {
    category?: string;
    location_id?: number;
    keyword_type?: string;
    date_from?: string;
    date_to?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params.category) qs.set("category", params.category);
    if (params.location_id !== undefined) qs.set("location_id", String(params.location_id));
    if (params.keyword_type) qs.set("keyword_type", params.keyword_type);
    if (params.date_from) qs.set("date_from", params.date_from);
    if (params.date_to) qs.set("date_to", params.date_to);
    return searchRequest<Record<string, any>>(`/analytics/trends?${qs.toString()}`);
  },

  getDeterministicInsights: () =>
    searchRequest<Record<string, any>>("/insights/deterministic"),

  estimateCollection: (batchSize = 20, onlyUncollected = true) =>
    searchRequest<Record<string, any>>(
      `/collection/estimate?batch_size=${batchSize}&only_uncollected=${onlyUncollected}`,
      { method: "POST" }
    ),

  listCompetitors: () =>
    searchRequest<{
      brands: Array<{
        name: string;
        is_own_brand: boolean;
        segment: string;
        tracked_keywords: string[];
        tracked_keyword_count: number;
        has_metrics: boolean;
        avg_monthly_searches: number | null;
      }>;
      disclaimer: string;
    }>("/competitors"),

  exportMetricsCsvUrl: () => `${API_BASE}/export/metrics.csv`,
  exportReportPdfUrl: () => `${API_BASE}/export/report.pdf`,
  exportReportExcelUrl: () => `${API_BASE}/export/report.xlsx`,

  downloadExportFile: async (
    endpoint: "/export/report.xlsx" | "/export/report.pdf" | "/export/metrics.csv",
    fallbackFilename: string
  ): Promise<{ filename: string; sizeBytes: number }> => {
    const res = await fetch(`${API_BASE}${endpoint}`, {
      method: "GET",
      credentials: "include",
    });
    if (!res.ok) {
      let detail = `Download failed (HTTP ${res.status})`;
      if (res.status === 401) {
        detail = "Your session has expired. Please sign in again to download reports.";
      } else {
        try {
          const body: unknown = await res.json();
          if (body && typeof body === "object" && "detail" in body) {
            const raw = (body as { detail: unknown }).detail;
            detail = typeof raw === "string" ? raw : JSON.stringify(raw);
          }
        } catch {
          // Ignore non-JSON error payloads
        }
      }
      throw new Error(detail);
    }

    const disp = res.headers.get("content-disposition") || "";
    const match = disp.match(/filename="?([^";]+)"?/i);
    const filename = match ? match[1] : fallbackFilename;

    const blob = await res.blob();
    if (!blob || blob.size === 0) {
      throw new Error("The server returned an empty file.");
    }

    const url = URL.createObjectURL(blob);
    try {
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    return { filename, sizeBytes: blob.size };
  },

  checkCustomKeywordsCache: (payload: {
    keywords: string[];
    location_id?: number | null;
    geo_target_constant: string;
  }) =>
    searchRequest<Record<string, any>>("/custom-keywords/check-cache", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  researchCustomKeywords: (payload: {
    keywords: string[];
    location_id?: number | null;
    geo_target_constant: string;
    include_related: boolean;
    confirmed: boolean;
  }) =>
    searchRequest<Record<string, any>>("/custom-keywords/research", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  saveCustomKeywords: (payload: { items: Array<Record<string, any>> }) =>
    searchRequest<{
      saved_count: number;
      skipped_duplicates: string[];
      metrics_saved: number;
      saved_keywords: Array<Record<string, any>>;
    }>("/custom-keywords/save", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
