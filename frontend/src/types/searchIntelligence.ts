export interface KeywordRead {
  id: number;
  keyword: string;
  normalized_keyword: string;
  category: string;
  description: string | null;
  location_id: number | null;
  location_name: string | null;
  keyword_type?: string;
  search_intent?: string;
  competitor_brand?: string | null;
  target_geo_constant?: string | null;
  language_constant?: string;
  priority?: string;
  collection_status?: string;
  is_close_variant?: boolean;
  is_active: boolean;
  metric_count: number;
  latest_search_volume: number | null;
  avg_monthly_searches?: number | null;
  observed_period_growth_pct?: number | null;
  latest_competition_level: string | null;
  latest_trend_interest: string | number | null;
  latest_trend_direction: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedKeywordsResponse {
  items: KeywordRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface KeywordMetricRead {
  id: number;
  keyword_id: number;
  keyword: string;
  category: string;
  location_id: number | null;
  location_name: string | null;
  research_run_id: number | null;
  search_period: string;
  average_monthly_searches: number | null;
  google_reported_avg_searches?: number | null;
  competition_level: string | null;
  competition_index: string | number | null;
  low_top_of_page_bid_micros: number | null;
  high_top_of_page_bid_micros: number | null;
  currency_code?: string | null;
  geo_scope?: string | null;
  geo_target_constant?: string | null;
  language_constant?: string | null;
  search_network?: string | null;
  is_snapshot_estimate?: boolean;
  trend_interest: string | number | null;
  source_type: string;
  provenance: string;
  collected_at: string;
  created_at: string;
}

export interface PaginatedMetricsResponse {
  items: KeywordMetricRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface KeywordTrendAnalysisRead {
  id: number;
  keyword_id: number;
  location_id: number | null;
  location_name: string | null;
  research_run_id: number | null;
  analysis_period: string;
  demand_summary: string;
  trend_direction: string;
  opportunity_score: string | number | null;
  confidence_score: string | number | null;
  analysis_model: string | null;
  generated_at: string;
}

export interface KeywordDetailResponse extends KeywordRead {
  recent_metrics: KeywordMetricRead[];
  trend_analyses: KeywordTrendAnalysisRead[];
}

export interface SearchLocationSummaryRead {
  location_id: number;
  location_name: string;
  district: string | null;
  corridor: string | null;
  latitude?: number | null;
  longitude?: number | null;
  tracked_keyword_count: number;
  metric_record_count: number;
  distinct_periods: string[];
  max_monthly_searches: number | null;
  mean_monthly_searches: string | number | null;
  mean_trend_interest: string | number | null;
  rising_keyword_count: number;
  declining_keyword_count: number;
  stable_keyword_count: number;
  insufficient_keyword_count: number;
  trend_direction: string;
  opportunity_score: string | number | null;
  confidence_score: string | number;
  score_explanation: string;
  top_keywords: string[];
}

export interface KeywordResearchRunRead {
  id: number;
  trigger_type: string;
  execution_status: string;
  source_types: string[] | null;
  started_at: string;
  completed_at: string | null;
  total_keywords: number;
  total_locations: number;
  total_metrics_collected: number;
  error_message: string | null;
  idempotency_key: string | null;
  created_at: string;
}

export interface PaginatedRunsResponse {
  items: KeywordResearchRunRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface AstraLocationComparisonItem {
  location_name: string;
  observed_summary: string;
  ai_interpretation: string;
  has_sufficient_data: boolean;
}

export interface QuantitativeLocationScoreItem {
  location_name: string;
  metric_record_count: number;
  mean_monthly_searches: string | null;
  mean_trend_interest: string | null;
  trend_direction: string;
  opportunity_score: string | null;
  confidence_score: string;
  score_explanation: string;
}

export interface SearchReportKeyFindings {
  status?: string;
  total_metrics?: number;
  source_types_present?: string[];
  high_demand_keywords?: string[];
  high_interest_locations?: string[];
  growing_search_categories?: string[];
  category_findings?: string[];
  location_comparison?: AstraLocationComparisonItem[];
  quantitative_location_scores?: QuantitativeLocationScoreItem[];
  emerging_opportunities?: string[];
  risks_and_limitations?: string[];
  data_coverage_note?: string;
  supporting_data_references?: string[];
  disclaimer?: string;
  token_usage?: {
    input_tokens: number | null;
    output_tokens: number | null;
    total_tokens: number | null;
  };
}

export interface SearchReportRead {
  id: number;
  research_run_id: number | null;
  report_title: string;
  report_period: string;
  executive_summary: string;
  key_findings: SearchReportKeyFindings | null;
  recommendations: string[] | null;
  confidence_score: string | number | null;
  analysis_model: string | null;
  generated_at: string;
}

export interface PaginatedReportsResponse {
  items: SearchReportRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface SearchSummaryResponse {
  total_keywords: number;
  active_keywords: number;
  monitored_locations_count: number;
  total_metrics_collected: number;
  high_interest_keywords_count: number;
  latest_research_run: KeywordResearchRunRead | null;
  latest_report: SearchReportRead | null;
  source_breakdown: Record<string, number>;
}

export interface SearchAnalysisRunResponse {
  status: string;
  report_id: number;
  report_title: string;
  report_period: string;
  confidence_score: string | number | null;
  analysis_model: string | null;
  keyword_analyses_saved: number;
  keyword_analyses_updated: number;
}

export type KeywordTailType = "all" | "short_tail" | "long_tail";

export interface KeywordFilters {
  q: string;
  category: string;
  location_id: string;
  is_active: string;
  keyword_type?: KeywordTailType;
  page: number;
  page_size: number;
}

export interface MetricFilters {
  q: string;
  location_id: string;
  source_type: string;
  search_period?: string;
  page: number;
  page_size: number;
}

export interface GlobalSearchAnalysisFilters {
  searchPeriod: string;
  locationId: string;
  q: string;
  keywordType: KeywordTailType;
  sourceType: string;
  category: string;
}

export interface GoogleAdsStatusResponse {
  configured: boolean;
  api_version: string;
  customer_id_masked: string | null;
  developer_token_configured: boolean;
  mcc_login_customer_id_configured: boolean;
  access_token_cached: boolean;
  access_token_expires_in_seconds: number | null;
  read_only_mode: boolean;
}

export interface MonthlySearchVolumeRead {
  year: number;
  month: number;
  search_period: string;
  monthly_searches: number | null;
}

export interface GoogleAdsKeywordResultRead {
  keyword: string;
  close_variants: string[];
  average_monthly_searches: number | null;
  competition_level: string | null;
  competition_index: string | number | null;
  low_top_of_page_bid_micros: number | null;
  high_top_of_page_bid_micros: number | null;
  monthly_volumes: MonthlySearchVolumeRead[];
  source_type: string;
  provenance: string;
}

export interface GoogleAdsKeywordIdeasResponse {
  items: GoogleAdsKeywordResultRead[];
  next_page_token: string | null;
  total_returned: number;
  geo_target_constants: string[];
  keywords_created: number;
  metrics_saved: number;
  duplicates_skipped: number;
}

export interface GoogleAdsHistoricalMetricsResponse {
  items: GoogleAdsKeywordResultRead[];
  total_returned: number;
  geo_target_constants: string[];
  keywords_created: number;
  metrics_saved: number;
  duplicates_skipped: number;
}
