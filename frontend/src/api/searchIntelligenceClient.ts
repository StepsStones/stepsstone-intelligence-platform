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
};
