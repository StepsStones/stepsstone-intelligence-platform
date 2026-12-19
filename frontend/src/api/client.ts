import type {
  AutomationDashboardResponse,
  AutomationExecutionItem,
  AutomationStatusPayload,
  ControlCentreMetrics,
  DashboardSummary,
  InfrastructureIntelligenceOverviewResponse,
  InfrastructureProjectDetail,
  MonitoredLocation,
  PaginatedProjectsResponse,
  ProjectFilters,
  ProjectTender,
  ResearchPreflightPreview,
  ResearchRun,
  VerificationAudit,
} from "../types/intelligence";

const API_BASE =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    ...init,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // Ignore parse errors on non-JSON error responses
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const apiClient = {
  getSummary: () => request<DashboardSummary>("/projects/summary"),

  listProjects: (filters: ProjectFilters) => {
    const params = new URLSearchParams();
    if (filters.q.trim()) params.set("q", filters.q.trim());
    if (filters.location) params.set("location", filters.location);
    if (filters.category) params.set("category", filters.category);
    if (filters.status) params.set("status", filters.status);
    if (filters.verification_status) params.set("verification_status", filters.verification_status);
    if (filters.tender_status) params.set("tender_status", filters.tender_status);
    if (filters.geographic_impact) params.set("geographic_impact", filters.geographic_impact);
    if (filters.announcement_date_from)
      params.set("announcement_date_from", filters.announcement_date_from);
    if (filters.announcement_date_to)
      params.set("announcement_date_to", filters.announcement_date_to);
    if (filters.sort_by) params.set("sort_by", filters.sort_by);
    if (filters.sort_order) params.set("sort_order", filters.sort_order);
    params.set("page", String(filters.page));
    params.set("page_size", String(filters.page_size));
    return request<PaginatedProjectsResponse>(`/projects?${params.toString()}`);
  },

  getProjectDetail: (projectId: number) =>
    request<InfrastructureProjectDetail>(`/projects/${projectId}`),

  getVerificationAudit: (projectId: number) =>
    request<VerificationAudit>(`/projects/${projectId}/verification-audit`),

  getProjectTenders: (projectId: number) =>
    request<ProjectTender[]>(`/projects/${projectId}/tenders`),

  getControlCentre: () => request<ControlCentreMetrics>("/research/control-centre"),

  listLocations: (activeOnly = false) =>
    request<MonitoredLocation[]>(`/locations?active_only=${activeOnly}`),

  createLocation: (payload: {
    name: string;
    district?: string;
    corridor?: string;
    priority?: number;
    notes?: string;
  }) =>
    request<MonitoredLocation>("/locations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateLocation: (locationId: number, payload: Partial<MonitoredLocation>) =>
    request<MonitoredLocation>(`/locations/${locationId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listResearchRuns: () => request<ResearchRun[]>("/research/runs"),

  getIntelligenceOverview: () =>
    request<InfrastructureIntelligenceOverviewResponse>("/projects/intelligence-overview"),

  getResearchRun: (runId: number) => request<ResearchRun>(`/research/runs/${runId}`),

  triggerResearchRun: (payload: {
    locations?: string[];
    categories?: string[];
    background?: boolean;
  }) =>
    request<ResearchRun>("/research/run", {
      method: "POST",
      body: JSON.stringify({
        locations: payload.locations?.length ? payload.locations : null,
        categories: payload.categories?.length ? payload.categories : null,
        trigger_type: "manual",
        background: payload.background ?? true,
      }),
    }),

  getAutomationStatus: () => request<AutomationStatusPayload>("/automation/status"),

  getResearchPreflight: (locations?: string[]) => {
    const params = new URLSearchParams();
    for (const loc of locations || []) {
      const cleaned = loc.trim();
      if (cleaned) params.append("locations", cleaned);
    }
    const qs = params.toString();
    return request<ResearchPreflightPreview>(
      `/automation/research-preflight${qs ? `?${qs}` : ""}`
    );
  },

  getAutomationDashboard: () => request<AutomationDashboardResponse>("/automation/dashboard"),

  pauseAutomation: (adminKey: string, reason?: string) =>
    request<unknown>("/automation/pause", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
      body: JSON.stringify(reason?.trim() ? { reason: reason.trim() } : {}),
    }),

  resumeAutomation: (adminKey: string) =>
    request<unknown>("/automation/resume", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
    }),

  recoverAutomation: (adminKey: string) =>
    request<{ recovered_executions: number; timed_out_executions: number; recovered_steps: number }>(
      "/automation/recover",
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Automation-Admin-Key": adminKey,
          "X-Automation-Role": "admin",
        },
      }
    ),

  cancelAutomationExecution: (executionId: number, adminKey: string) =>
    request<AutomationExecutionItem>(`/automation/executions/${executionId}/cancel`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
    }),

  retryAutomationResearch: (executionId: number, adminKey: string) =>
    request<AutomationExecutionItem>(`/automation/executions/${executionId}/research/retry`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
    }),

  listAutomationExecutions: (page = 1, pageSize = 5) =>
    request<{ total: number; page: number; page_size: number; items: AutomationExecutionItem[] }>(
      `/automation/executions?page=${page}&page_size=${pageSize}`
    ),

  getAutomationExecution: (executionId: number) =>
    request<AutomationExecutionItem>(`/automation/executions/${executionId}`),

  startManualSingleResearch: (
    adminKey: string,
    payload?: {
      locations?: string[];
      idempotency_key?: string;
      background?: boolean;
      generate_reports?: boolean;
      send_email?: boolean;
      notes?: string;
    }
  ) =>
    request<{
      execution: AutomationExecutionItem;
      duplicate_prevented: boolean;
      schedule_next_at: string | null;
      message: string;
    }>("/automation/executions/start", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
      body: JSON.stringify({
        dry_run: false,
        execute_research: true,
        locations: payload?.locations?.length ? payload.locations : undefined,
        idempotency_key: payload?.idempotency_key || undefined,
        background: payload?.background ?? true,
        generate_reports: payload?.generate_reports ?? true,
        use_ai_reports: false,
        send_email: payload?.send_email ?? false,
        notes: payload?.notes || "Manual UI Single-Request Infrastructure Research (₹50 Cap)",
      }),
    }),

  retryAutomationReports: (executionId: number, adminKey: string) =>
    request<unknown>(`/automation/executions/${executionId}/reports/retry`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
      body: JSON.stringify({ use_ai: false, retry_failed_only: true }),
    }),

  retryAutomationEmails: (executionId: number, adminKey: string) =>
    request<unknown>(`/automation/executions/${executionId}/email/retry`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
    }),

  downloadAutomationPdfBlob: async (path: string, adminKey: string): Promise<Blob> => {
    const res = await fetch(`${API_BASE}${path}`, {
      method: "GET",
      headers: {
        "X-Automation-Admin-Key": adminKey,
        "X-Automation-Role": "admin",
      },
    });
    if (!res.ok) {
      let detail = `Download failed (${res.status})`;
      try {
        const body = await res.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        // Ignore parse failure
      }
      throw new Error(detail);
    }
    return res.blob();
  },
};
