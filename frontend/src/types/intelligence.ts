export interface CategoryCount {
  category: string;
  count: number;
}

export interface LocationCount {
  location: string;
  count: number;
}

export interface ResearchRun {
  id: number;
  trigger_type: string;
  status: string;
  target_locations: string[] | null;
  search_queries: string[] | null;
  model_used: string | null;
  projects_discovered: number;
  projects_created: number;
  projects_updated: number;
  duplicates_skipped: number;
  error_message: string | null;
  idempotency_key: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface DashboardSummary {
  total_projects: number;
  newly_announced_projects: number;
  ongoing_projects: number;
  completed_projects: number;
  proposed_projects: number;
  awaiting_approval_projects: number;
  verified_projects: number;
  unverified_projects: number;
  by_category: CategoryCount[];
  by_location: LocationCount[];
  latest_run: ResearchRun | null;
}

export interface InfrastructureSource {
  id: number;
  source_title: string | null;
  source_url: string;
  source_domain: string | null;
  source_type: string | null;
  is_official: boolean;
  published_date: string | null;
  retrieved_at: string;
  source_organization: string | null;
  verification_status: string | null;
  source_tier: string | null;
  source_tier_label: string | null;
  syndication_group: string | null;
  is_syndicated_copy: boolean;
  supporting_evidence: string | null;
}

export interface ProjectLocationMapping {
  id: number;
  location_id: number;
  location_name: string;
  corridor: string | null;
  relevance_type: string;
  distance_note: string | null;
  impact_summary: string | null;
  impact_classification: string | null;
  evidence_basis: string | null;
  coordinates_verified: boolean;
  chainage_range: string | null;
  chainage_consistency_status: string | null;
  chainage_notes: string | null;
  geographic_confidence: string | null;
  validation_rules_applied: string[] | null;
}

export interface ProjectEvidenceClaim {
  id: number;
  claim_category: string;
  claim_text: string;
  extracted_value: string | null;
  source_organization: string | null;
  source_url: string;
  publication_date: string | null;
  retrieved_at: string;
  source_type: string | null;
  source_tier: string | null;
  verification_status: string;
  relationship_type: string;
  verification_outcome: string;
  supporting_evidence: string | null;
  confidence_assessment: string | null;
  confidence_score: number | null;
  confidence_rationale: string | null;
  syndication_group: string | null;
  is_independent_confirmation: boolean;
  is_conflicting: boolean;
  conflict_group: string | null;
  conflict_explanation: string | null;
}

export interface TenderStatusHistoryItem {
  id: number;
  previous_status: string | null;
  new_status: string;
  event_type: string;
  event_date: string | null;
  summary: string | null;
  source_url: string | null;
  source_tier: string | null;
  recorded_at: string;
}

export interface ProjectTender {
  id: number;
  project_id: number;
  tender_id: string | null;
  tender_reference_number: string | null;
  tender_title: string;
  issuing_authority: string | null;
  portal_name: string | null;
  portal_url: string | null;
  tender_status: string;
  publication_date: string | null;
  bid_submission_deadline: string | null;
  tender_value: string | null;
  corrigenda_count: number;
  latest_corrigendum_date: string | null;
  technical_evaluation_date: string | null;
  financial_evaluation_date: string | null;
  award_status: string | null;
  contractor_name: string | null;
  award_value: string | null;
  cancellation_date: string | null;
  cancellation_reason: string | null;
  cancellation_document_url: string | null;
  retender_reference_id: string | null;
  parent_tender_record_id: number | null;
  source_evidence_url: string | null;
  source_tier: string | null;
  verification_outcome: string | null;
  is_official_tender_record?: boolean;
  is_unverified_lead?: boolean;
  last_verified_at: string | null;
  created_at: string;
  updated_at: string;
  history: TenderStatusHistoryItem[];
}

export interface ProjectLifecycleEvent {
  id: number | null;
  project_id: number | null;
  event_type: string;
  previous_value: string | null;
  new_value: string | null;
  event_summary: string;
  event_date: string | null;
  source_url: string | null;
  source_tier: string | null;
  verification_outcome: string | null;
  is_inferred: boolean;
  recorded_at: string | null;
}

export interface EvaluatedSourceAudit {
  source_id: number | null;
  source_url: string;
  source_domain: string | null;
  source_title: string | null;
  source_organization: string | null;
  source_tier: string;
  source_tier_label: string;
  is_official: boolean;
  subtype_note: string;
  published_date: string | null;
  syndication_group: string | null;
  is_syndicated_copy: boolean;
  counts_as_independent: boolean;
}

export interface EvaluatedClaimAudit {
  claim_id: number | null;
  claim_category: string;
  claim_text: string;
  extracted_value: string | null;
  source_url: string;
  source_organization: string | null;
  source_tier: string;
  publication_date: string | null;
  retrieved_at: string | null;
  supporting_evidence: string | null;
  relationship_type: string;
  verification_outcome: string;
  is_conflicting: boolean;
  is_independent_confirmation: boolean;
  syndication_group: string | null;
  confidence_rationale: string;
}

export interface VerificationAudit {
  project_id: number;
  stored_verification_status: string;
  recommended_verification_status: string;
  status_discrepancy_detected: boolean;
  status_discrepancy_note: string | null;
  verification_score: number;
  verification_score_rationale: string;
  verification_breakdown: Record<string, unknown>;
  disclaimer: string;
  official_sources_count: number;
  tender_portal_sources_count: number;
  independent_news_count: number;
  syndicated_news_count: number;
  secondary_aggregator_count: number;
  unverified_sources_count: number;
  verified_claims_count: number;
  secondary_claims_count: number;
  conflicting_claims_count: number;
  unverified_claims_count: number;
  evaluated_sources: EvaluatedSourceAudit[];
  evaluated_claims: EvaluatedClaimAudit[];
  notes: string[];
}

export interface ProjectStatusHistory {
  id: number;
  previous_status: string | null;
  new_status: string;
  previous_verification_status: string | null;
  new_verification_status: string | null;
  change_summary: string | null;
  changed_fields: Record<string, unknown> | null;
  source_url: string | null;
  changed_at: string;
}

export interface AIAnalysis {
  id: number;
  project_id: number;
  research_run_id: number | null;
  executive_summary: string;
  infrastructure_details: string;
  geographic_relevance: string;
  connectivity_benefits: string;
  real_estate_opportunities: string;
  risks_and_limitations: string;
  recommended_monitoring_action: string;
  verified_facts: string[] | null;
  ai_assessments: string[] | null;
  confidence_level: "high" | "medium" | "low" | string;
  confidence_score: number | null;
  confidence_rationale: string | null;
  disclaimer: string;
  model_used: string | null;
  is_latest: boolean;
  created_at: string;
}

export interface InfrastructureProjectListItem {
  id: number;
  project_name: string;
  category: string;
  description: string | null;
  announcing_authority: string | null;
  announcement_date: string | null;
  expected_completion_date: string | null;
  status: string;
  estimated_cost: string | null;
  primary_location: string | null;
  district: string | null;
  nearby_growth_corridors: string[] | null;
  verification_status: string;
  first_researched_at: string;
  last_researched_at: string;
  source_count: number;
  primary_source_url: string | null;
  has_ai_analysis: boolean;
  confidence_level: string | null;
  verification_score?: number | null;
  recommended_verification_status?: string | null;
  latest_tender_status?: string | null;
  latest_tender_id?: string | null;
  has_cancelled_tender?: boolean;
  has_retendered?: boolean;
  has_conflicting_claims?: boolean;
  official_sources_count?: number;
  secondary_sources_count?: number;
  verified_official_tenders_count?: number;
  unverified_secondary_leads_count?: number;
}

export interface InfrastructureProjectDetail extends InfrastructureProjectListItem {
  connectivity_benefits: string | null;
  real_estate_impact: string | null;
  latest_research_run_id: number | null;
  deep_research_count?: number;
  last_deep_research_at?: string | null;
  completeness_score?: number | null;
  latest_lifecycle_event?: string | null;
  created_at: string;
  updated_at: string;
  sources: InfrastructureSource[];
  location_mappings: ProjectLocationMapping[];
  status_history: ProjectStatusHistory[];
  evidence_claims?: ProjectEvidenceClaim[];
  tenders?: ProjectTender[];
  lifecycle_events?: ProjectLifecycleEvent[];
  verification_audit?: VerificationAudit | null;
  missing_information_alerts?: string[];
  latest_ai_analysis: AIAnalysis | null;
  business_impact?: ProjectBusinessImpact | null;
}

export interface PaginatedProjectsResponse {
  items: InfrastructureProjectListItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface MonitoredLocation {
  id: number;
  name: string;
  normalized_name: string;
  district: string | null;
  corridor: string | null;
  latitude: number | null;
  longitude: number | null;
  priority: number;
  is_active: boolean;
  notes: string | null;
  project_count: number;
  created_at: string;
  updated_at: string;
}

export interface RecentErrorItem {
  run_id: number;
  target_project_id: number | null;
  run_scope: string;
  error_category: string;
  error_message: string;
  started_at: string;
}

export interface ControlCentreMetrics {
  total_projects: number;
  projects_researched: number;
  projects_requiring_updates: number;
  projects_with_incomplete_evidence: number;
  newly_discovered_projects: number;
  projects_with_conflicting_claims: number;
  total_research_runs: number;
  successful_runs: number;
  failed_runs: number;
  running_runs: number;
  projects_created_total: number;
  projects_updated_total: number;
  officially_verified_projects: number;
  secondary_supported_projects: number;
  evidence_verification_coverage_pct: number;
  tender_events_count: number;
  cancelled_tenders_count: number;
  retendered_tenders_count: number;
  conflicting_claims_total: number;
  missing_sources_projects_count: number;
  verification_discrepancy_projects_count: number;
  latest_research_at: string | null;
  latest_deep_research_at: string | null;
  scheduled_interval_days: number;
  schedule_active_verified: boolean;
  total_input_tokens: number | null;
  total_output_tokens: number | null;
  total_tokens: number | null;
  token_usage_available?: boolean;
  estimated_cost_usd: string | null;
  cost_rates_configured: boolean;
  projects_with_direct_scope?: number;
  projects_with_unverified_coordinates?: number;
  chainage_mismatch_projects_count?: number;
  verified_coordinates_mappings_count?: number;
  recent_errors?: RecentErrorItem[];
}

export interface ProjectFilters {
  q: string;
  location: string;
  category: string;
  status: string;
  verification_status: string;
  tender_status: string;
  geographic_impact: string;
  announcement_date_from: string;
  announcement_date_to: string;
  sort_by?: "last_researched_at" | "announcement_date" | "project_name" | "created_at";
  sort_order?: "asc" | "desc";
  page: number;
  page_size: number;
}

export interface AutomationExecutionStepItem {
  id: number;
  execution_id: number;
  step_name: string;
  step_order: number;
  status: string;
  attempt_count: number;
  details_json: Record<string, unknown> | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface AutomationProjectReportLinkItem {
  id: number;
  execution_id: number;
  project_id: number;
  ai_analysis_id: number | null;
  version_number: number | null;
  report_status: string;
  pdf_file_path: string | null;
  pdf_size_bytes: number | null;
  error_message: string | null;
}

export interface AutomationConsolidatedReportItem {
  id: number;
  execution_id: number;
  report_title: string;
  research_period_label: string | null;
  executive_summary: string;
  projects_covered_count: number;
  new_projects_count: number;
  updated_projects_count: number;
  status_changes_count: number;
  conflicts_count: number;
  pdf_file_path: string | null;
  pdf_size_bytes: number | null;
  generation_status: string;
  error_message: string | null;
  generated_at: string;
}

export interface AutomationEmailDeliveryItem {
  id: number;
  execution_id: number | null;
  delivery_classification?: string;
  recipient_email: string | null;
  recipient_type: string;
  subject: string | null;
  delivery_status: string;
  attempt_count: number;
  provider_message_id: string | null;
  attached_files_json: Array<{
    kind?: string;
    filename?: string;
    size_bytes?: number;
    sha256?: string;
    project_id?: number | null;
  }>;
  attachment_total_bytes: number | null;
  links_fallback_used: boolean;
  provider_response_json?: {
    provider?: string;
    host?: string;
    port?: number;
    security?: string;
    status_code?: number | null;
    server_reply?: string;
    from_email?: string;
    delivery_classification?: string;
  } | null;
  error_category: string | null;
  error_message: string | null;
  last_attempt_at: string | null;
  next_retry_at: string | null;
  sent_at: string | null;
}

export interface EmailReadinessSummary {
  smtp_enabled: boolean;
  configured: boolean;
  smtp_host: string | null;
  smtp_port: number;
  security_mode: string;
  smtp_auth_configured: boolean;
  from_email?: string | null;
  from_email_configured: boolean;
  from_name: string;
  configured_to_emails?: string[];
  configured_cc_emails?: string[];
  configured_recipient_count: number;
  configured_cc_count: number;
  invalid_recipients_count: number;
  max_attachment_bytes: number;
  max_individual_attachments: number;
  issues: string[];
}

export interface AutomationExecutionItem {
  id: number;
  execution_uid: string;
  trigger_source: string;
  trigger_category?: "automatic" | "manual" | string;
  budget_scope?: string;
  status: string;
  current_stage: string;
  retry_count?: number;
  max_retries?: number;
  projects_discovered: number;
  projects_created: number;
  projects_updated: number;
  duplicates_skipped?: number;
  sources_collected?: number;
  reports_generated: number;
  consolidated_report_pdf_path: string | null;
  email_delivery_status: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  reasoning_tokens?: number | null;
  total_tokens?: number | null;
  astra_requests_used?: number;
  web_search_tool_calls?: number | null;
  model_name?: string | null;
  input_token_limit?: number | null;
  output_token_limit?: number | null;
  web_search_call_limit?: number | null;
  estimated_max_cost_inr?: string | null;
  estimated_cost_usd?: string | null;
  estimated_cost_inr?: string | null;
  actual_cost_usd?: string | null;
  actual_cost_inr?: string | null;
  cost_is_estimated?: boolean;
  budget_cap_inr?: string | null;
  budget_exhausted?: boolean;
  budget_stop_reason?: string | null;
  execution_summary?: {
    single_request_mode?: boolean;
    single_request_telemetry?: {
      trigger_category?: string;
      budget_scope?: string;
      model_name?: string | null;
      astra_requests_used?: number;
      input_token_limit?: number | null;
      output_token_limit?: number | null;
      web_search_call_limit?: number | null;
      web_search_tool_calls?: number | null;
      input_tokens?: number | null;
      output_tokens?: number | null;
      reasoning_tokens?: number | null;
      total_tokens?: number | null;
      estimated_max_cost_inr?: string | null;
      estimated_cost_inr?: string | null;
      actual_reported_cost_inr?: string | null;
      cost_is_estimated?: boolean;
      budget_cap_inr?: string | null;
      remaining_execution_budget_inr?: string | null;
      budget_stop_reason?: string | null;
      coverage_completeness?: string;
      partially_verified_count?: number;
      missing_information?: Array<{ project_name: string; missing_fields: string[] }>;
    };
  } | null;
  error_category?: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  steps: AutomationExecutionStepItem[];
  email_deliveries: AutomationEmailDeliveryItem[];
  project_report_links: AutomationProjectReportLinkItem[];
  consolidated_report: AutomationConsolidatedReportItem | null;
}

export interface AutomationStatusPayload {
  schedule: {
    workflow_key: string;
    workflow_name: string;
    is_enabled: boolean;
    is_paused: boolean;
    interval_days: number;
    cron_expression?: string | null;
    last_execution_at: string | null;
    next_scheduled_at: string | null;
    updated_by?: string | null;
  };
  latest_execution: AutomationExecutionItem | null;
  email_readiness: EmailReadinessSummary | null;
  phase_status: string;
}

export type ResearchTriggerLifecycleState =
  | "idle"
  | "awaiting_confirmation"
  | "in_progress"
  | "processing_results"
  | "completed"
  | "failed";

export interface ResearchPreflightPreview {
  allowed: boolean;
  reason: string | null;
  pricing_configured: boolean;
  pricing_configuration_status: string;
  currency_conversion_status: string;
  model_name: string;
  trigger_category: string;
  execution_budget_cap_inr: string | null;
  safe_target_inr: string | null;
  safety_reserve_pct: string;
  input_token_limit: number | null;
  output_token_limit: number | null;
  web_search_call_limit: number | null;
  base_input_tokens: number;
  estimated_max_usd: string | null;
  estimated_max_inr: string | null;
  cost_breakdown: Record<string, string>;
  scope_adjusted: boolean;
  selected_locations_count: number;
  schedule_paused: boolean;
  active_execution_in_flight: boolean;
  openai_configured: boolean;
}

export interface BudgetSummaryItem {
  billing_month: string;
  monthly_budget_usd: string | null;
  monthly_budget_inr: string | null;
  per_execution_budget_usd: string | null;
  usd_to_inr_rate: string | null;
  spent_usd: string;
  spent_inr: string | null;
  remaining_usd: string | null;
  remaining_inr: string | null;
  total_tokens_this_month: number;
  tracked_requests_count: number;
  succeeded_requests_count: number;
  failed_requests_count: number;
  incomplete_requests_count: number;
  blocked_requests_count: number;
  is_budget_exhausted: boolean;
  budget_exhaustion_reason: string | null;
  cap_limitation_note: string;
  single_execution_budget_inr?: string | null;
  automatic_monthly_budget_inr?: string | null;
  automatic_spent_inr?: string | null;
  automatic_remaining_inr?: string | null;
  manual_spent_inr?: string | null;
  manual_requests_count?: number;
  pricing_configured?: boolean;
}

export interface BudgetUsageLogItem {
  id: number;
  execution_id: number | null;
  operation_type: string;
  provider: string;
  model_name: string | null;
  request_status: string;
  billing_month: string;
  trigger_category?: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  reasoning_tokens?: number | null;
  total_tokens: number | null;
  web_search_calls?: number | null;
  estimated_cost_usd?: string | null;
  estimated_cost_inr?: string | null;
  actual_cost_usd: string | null;
  actual_cost_inr: string | null;
  cost_source?: string;
  notes: string | null;
  recorded_at: string;
}

export interface LocationCoverageItem {
  location_id: number;
  location_name: string;
  district: string | null;
  corridor: string | null;
  is_active: boolean;
  total_projects: number;
  verified_projects: number;
  partially_verified_projects: number;
  unverified_projects: number;
  direct_scope_projects: number;
  last_researched_at: string | null;
}

export interface ConfigurationReadinessItem {
  key: string;
  label: string;
  state: "configured" | "unconfigured" | "disabled" | "verified" | string;
  detail: string;
}

export interface HistoricalResearchRunItem {
  id: number;
  trigger_type: string;
  run_scope: string;
  status: string;
  projects_discovered: number;
  projects_created: number;
  projects_updated: number;
  duplicates_skipped: number;
  started_at: string;
  completed_at: string | null;
  error_message: string | null;
  is_automation_linked: boolean;
  linked_automation_execution_id: number | null;
}

export interface HistoricalResearchSection {
  total_runs: number;
  completed_runs: number;
  failed_runs: number;
  running_runs: number;
  projects_discovered_total: number;
  projects_created_total: number;
  projects_updated_total: number;
  runs: HistoricalResearchRunItem[];
}

export interface CategoryCoverageItem {
  category: string;
  in_active_research_plan?: boolean;
  category_role?: string;
  total_projects: number;
  verified_projects: number;
  incomplete_projects: number;
  conflicting_claims_projects: number;
  last_researched_at: string | null;
}

export interface FailedTaskItem {
  task_type: string;
  task_scope?: "automation" | "historical_module1" | string;
  execution_id: number | null;
  task_label: string;
  status: string;
  error_message: string | null;
  occurred_at: string | null;
}

export interface ExecutionHistoryEntry {
  execution: AutomationExecutionItem;
  duration_seconds: number | null;
  emails_sent_count: number;
  emails_failed_count: number;
  individual_reports_count: number;
  consolidated_pdf_ready: boolean;
}

export interface ReportLinkDashboardItem {
  id: number;
  execution_id: number;
  project_id: number;
  project_name: string;
  version_number: number | null;
  report_status: string;
  pdf_ready: boolean;
  pdf_size_bytes: number | null;
  generated_at: string;
  download_path: string | null;
  error_message: string | null;
}

export interface N8nIntegrationReadiness {
  activation_status: "not_configured" | "configured_but_inactive" | "active_and_verified" | "connection_error" | string;
  activation_label: string;
  status_note: string;
  webhook_endpoint: string;
  poll_endpoint: string;
  webhook_secret_configured: boolean;
  rotation_secret_configured: boolean;
  hmac_signing_configured: boolean;
  admin_key_configured: boolean;
  auth_status: string;
  expected_interval_days: number;
  scheduling_mode?: string;
  cron_is_exact_rolling_interval?: boolean;
  schedule_description?: string;
  cron_expression: string | null;
  next_scheduled_at: string | null;
  next_run_at?: string | null;
  n8n_workflow_active_verified: boolean;
  last_successful_trigger_at: string | null;
  last_successful_execution_id: number | null;
  last_failed_trigger_at: string | null;
  last_failed_execution_id: number | null;
  last_failed_reason: string | null;
}

export interface AutomationDashboardResponse {
  generated_at: string;
  phase_status: string;
  configuration_readiness?: ConfigurationReadinessItem[];
  overview: {
    overall_status: string;
    current_execution_status: string | null;
    last_execution_at: string | null;
    next_scheduled_at: string | null;
    next_run_at?: string | null;
    scheduling_mode?: string;
    interval_days: number;
    is_enabled: boolean;
    is_paused: boolean;
    pause_reason: string | null;
    total_executions: number;
    completed_executions: number;
    completed_with_errors_executions: number;
    failed_executions: number;
    running_executions: number;
    cancelled_executions: number;
  };
  schedule: {
    workflow_key: string;
    workflow_name: string;
    is_enabled: boolean;
    is_paused: boolean;
    interval_days: number;
    cron_expression: string | null;
    last_scheduled_at: string | null;
    last_execution_at: string | null;
    next_scheduled_at: string | null;
    n8n_workflow_active_verified: boolean;
    updated_by: string | null;
  };
  research_monitoring: {
    totals: {
      monitored_locations_count: number;
      planner_categories_count?: number;
      populated_categories_count?: number;
      categories_count: number;
      total_projects: number;
      officially_verified_projects: number;
      partially_verified_projects: number;
      unverified_projects: number;
      automation_projects_discovered: number;
      automation_projects_created: number;
      automation_projects_updated: number;
      automation_duplicates_skipped: number;
      failed_tasks_count: number;
    };
    locations: LocationCoverageItem[];
    categories: CategoryCoverageItem[];
    failed_tasks: FailedTaskItem[];
  };
  executions_history: ExecutionHistoryEntry[];
  historical_research_runs?: HistoricalResearchSection;
  failed_executions: ExecutionHistoryEntry[];
  reports_overview: {
    consolidated_reports: AutomationConsolidatedReportItem[];
    individual_reports: ReportLinkDashboardItem[];
    portfolio_report_summary?: {
      report_title: string;
      report_date: string | null;
      projects_covered: number;
      locations_covered: number;
      report_version: string;
      pdf_size_bytes: number | null;
      generation_status: string;
      email_delivery_status: string;
      source_links_total: number;
      official_sources_total: number;
      projects_with_official_source: number;
      projects_missing_official_source: number;
      download_path: string | null;
    } | null;
  };
  email_monitoring: {
    readiness: EmailReadinessSummary;
    latest_execution_id: number | null;
    latest_delivery_status: string;
    latest_sent_count: number;
    latest_failed_count: number;
    last_delivery_at: string | null;
    safe_error_message: string | null;
    latest_test_delivery?: AutomationEmailDeliveryItem | null;
    test_deliveries?: AutomationEmailDeliveryItem[];
  };
  budget_monitoring: {
    summary: BudgetSummaryItem;
    preflight_preview?: {
      allowed: boolean;
      reason: string | null;
      pricing_configured: boolean;
      model_name: string;
      trigger_category: string;
      execution_budget_cap_inr: string | null;
      safe_target_inr: string | null;
      safety_reserve_pct: string;
      input_token_limit: number | null;
      output_token_limit: number | null;
      web_search_call_limit: number | null;
      base_input_tokens: number;
      estimated_max_usd: string | null;
      estimated_max_inr: string | null;
      cost_breakdown: Record<string, string>;
      scope_adjusted: boolean;
    } | null;
    current_execution_usage: {
      execution_id: number | null;
      execution_uid: string | null;
      execution_status: string | null;
      trigger_category?: string | null;
      model_name?: string | null;
      astra_requests_used?: number | null;
      input_token_limit?: number | null;
      output_token_limit?: number | null;
      web_search_call_limit?: number | null;
      web_search_tool_calls?: number | null;
      input_tokens: number | null;
      output_tokens: number | null;
      reasoning_tokens?: number | null;
      total_tokens: number | null;
      estimated_max_cost_inr?: string | null;
      estimated_cost_inr?: string | null;
      actual_cost_usd: string | null;
      actual_cost_inr: string | null;
      cost_is_estimated?: boolean;
      budget_cap_inr?: string | null;
      remaining_execution_budget_inr?: string | null;
      budget_stop_reason?: string | null;
    };
    recent_logs: BudgetUsageLogItem[];
  };
  n8n_integration: N8nIntegrationReadiness;
}

export interface ProjectImpactArea {
  primary_impact_location: string;
  direct_corridors: string[];
  corridor_associations: string[];
  nearby_locations: string[];
  affected_places_and_nodes: string;
  connectivity_impact: string;
  geographic_evidence: string[];
}

export interface StepsStoneRelevance {
  classification: string;
  classification_rationale: string;
  disclaimer: string;
  residential_plot_opportunities: string;
  apartment_development_opportunities: string;
  senior_living_aalam: string;
  industrial_and_employment_growth: string;
  property_acquisition_intelligence: string;
}

export interface ProjectBusinessImpact {
  project_id: number;
  ai_summary_source: string;
  ai_summary_label: string;
  ai_summary_text: string;
  ai_confidence_level: string | null;
  ai_confidence_score: number | null;
  impact_area: ProjectImpactArea;
  stepsstone_relevance: StepsStoneRelevance;
  next_milestone: string;
  missing_fields: string[];
  has_official_project_specific_source: boolean;
  official_source_title: string;
  official_source_url: string | null;
}

export interface LocationImpactProfile {
  location_id: number | null;
  location_name: string;
  corridor: string | null;
  project_count: number;
  direct_scope_count: number;
  corridor_association_count: number;
  impact_dimensions: string[];
  status_breakdown: Record<string, number>;
  category_breakdown: Record<string, number>;
  important_authorities: string[];
  projects: Array<{
    project_id: number;
    project_name: string;
    category: string;
    status: string;
    verification_status: string;
    relevance_type: string;
    impact_classification: string;
    business_relevance: string;
    official_source_title: string;
    official_source_url: string | null;
  }>;
  official_sources: Array<{
    project_id: number;
    title: string;
    url: string;
    organization: string;
  }>;
  location_impact_narrative: string;
  summary: string;
}

export interface ManagementWatchlistItem {
  project_id: number;
  project_name: string;
  location: string;
  current_status: string;
  verification_status: string;
  business_relevance: string;
  why_it_matters: string;
  next_milestone: string;
  official_source_title: string;
  official_source_url: string | null;
}

export interface InfrastructureIntelligenceOverviewResponse {
  section_title: string;
  report_version: string;
  portfolio_metrics: Record<string, number>;
  cycle_metrics: {
    new_projects: number;
    updated_projects: number;
    status_changes: number;
    duplicates_skipped: number | null;
    failed_research_tasks: number | null;
    last_research_date: string | null;
    next_scheduled_research_date: string | null;
  };
  charts: {
    verification_distribution?: Array<{ label: string; value: number }>;
    category_distribution?: Array<{ label: string; value: number }>;
    status_distribution?: Array<{ label: string; value: number }>;
    location_coverage?: Array<{ label: string; total: number; direct: number; corridor: number }>;
    business_relevance_distribution?: Array<{ label: string; value: number }>;
  };
  location_impact_analysis: LocationImpactProfile[];
  growth_corridor_intelligence: string[];
  business_opportunity_intelligence: {
    residential_plots?: string;
    apartments?: string;
    senior_living_aalam?: string;
    industrial_and_employment?: string;
    acquisition_guidance?: string;
  };
  management_watchlist: ManagementWatchlistItem[];
}
