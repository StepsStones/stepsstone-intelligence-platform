import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  MapPin,
  Menu,
  RefreshCw,
} from "lucide-react";
import { apiClient } from "./api/client";
import { LoginPage } from "./components/auth/LoginPage";
import { LatestResearchCard } from "./components/LatestResearchCard";
import {
  SidebarNav,
  type PlatformModule,
  type SearchSubPage,
} from "./components/layout/SidebarNav";
import { LocationsModal } from "./components/LocationsModal";
import { ProjectDetailDrawer } from "./components/ProjectDetailDrawer";
import { ProjectTable } from "./components/ProjectTable";
import { SummaryCards } from "./components/SummaryCards";

const SearchIntelligenceView = lazy(() =>
  import("./components/search/SearchIntelligenceView").then((m) => ({
    default: m.SearchIntelligenceView,
  }))
);
const AutomationControlCentreView = lazy(() =>
  import("./components/automation/AutomationControlCentreView").then((m) => ({
    default: m.AutomationControlCentreView,
  }))
);
const InfrastructureAnalyticsCharts = lazy(() =>
  import("./components/InfrastructureAnalyticsCharts").then((m) => ({
    default: m.InfrastructureAnalyticsCharts,
  }))
);
import type {
  AutomationStatusPayload,
  DashboardSummary,
  InfrastructureIntelligenceOverviewResponse,
  InfrastructureProjectDetail,
  InfrastructureProjectListItem,
  MonitoredLocation,
  PaginatedProjectsResponse,
  ProjectFilters,
  ResearchRun,
  ResearchTriggerLifecycleState,
} from "./types/intelligence";

const INITIAL_FILTERS: ProjectFilters = {
  q: "",
  location: "",
  category: "",
  status: "",
  verification_status: "",
  tender_status: "",
  geographic_impact: "",
  announcement_date_from: "",
  announcement_date_to: "",
  sort_by: "last_researched_at",
  sort_order: "desc",
  page: 1,
  page_size: 15,
};

const MODULE_META: Record<
  PlatformModule,
  { title: string; subtitle: string }
> = {
  infrastructure: {
    title: "Chennai Infrastructure & Real-Estate Corridor AI",
    subtitle: "Management Intelligence Command Centre · 12 Active Growth Corridors",
  },
  search: {
    title: "Search Intelligence",
    subtitle: "Module 2 · Property Buyer Search Demand & Location Trends",
  },
  automation: {
    title: "Automation Control Centre",
    subtitle: "15-Day Research Schedule, Report Archives & Management SMTP Delivery",
  },
};

export function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [activeModule, setActiveModule] = useState<PlatformModule>(() => {
    const saved = typeof window !== "undefined" ? window.localStorage.getItem("ss_active_module") : null;
    if (saved === "infrastructure" || saved === "search" || saved === "automation") return saved;
    return "infrastructure";
  });
  const [activeSearchPage, setActiveSearchPage] = useState<SearchSubPage>(() => {
    const saved = typeof window !== "undefined" ? window.localStorage.getItem("ss_active_search_page") : null;
    if (
      saved === "overview" ||
      saved === "locations" ||
      saved === "demand" ||
      saved === "competitors" ||
      saved === "opportunities" ||
      saved === "reports"
    ) {
      return saved;
    }
    return "overview";
  });

  useEffect(() => {
    window.localStorage.setItem("ss_active_module", activeModule);
  }, [activeModule]);

  useEffect(() => {
    window.localStorage.setItem("ss_active_search_page", activeSearchPage);
  }, [activeSearchPage]);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [overviewData, setOverviewData] =
    useState<InfrastructureIntelligenceOverviewResponse | null>(null);

  const [projectsData, setProjectsData] = useState<PaginatedProjectsResponse | null>(null);
  const [projectsError, setProjectsError] = useState<string | null>(null);
  const [locations, setLocations] = useState<MonitoredLocation[]>([]);
  const [runs, setRuns] = useState<ResearchRun[]>([]);
  const [autoStatus, setAutoStatus] = useState<AutomationStatusPayload | null>(null);
  const [filters, setFilters] = useState<ProjectFilters>(INITIAL_FILTERS);

  const [loadingProjects, setLoadingProjects] = useState(true);
  const [isRunningResearch, setIsRunningResearch] = useState(false);
  const [triggerState, setTriggerState] = useState<ResearchTriggerLifecycleState>("idle");
  const isSubmittingResearchRef = useRef(false);
  const [selectedProject, setSelectedProject] = useState<InfrastructureProjectDetail | null>(
    null
  );
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [locationsModalOpen, setLocationsModalOpen] = useState(false);
  const [banner, setBanner] = useState<{ type: "error" | "success"; text: string } | null>(
    null
  );

  const projectsTableRef = useRef<HTMLDivElement | null>(null);

  const loadDashboardOverview = useCallback(async () => {
    const [sumRes, locRes, runsRes, autoRes, overRes] = await Promise.all([
      apiClient.getSummary(),
      apiClient.listLocations(false),
      apiClient.listResearchRuns(),
      apiClient.getAutomationStatus().catch(() => null),
      apiClient.getIntelligenceOverview().catch(() => null),
    ]);
    setSummary(sumRes);
    setLocations(locRes);
    setRuns(runsRes);
    setAutoStatus(autoRes);
    if (overRes) setOverviewData(overRes);
  }, []);

  const loadProjects = useCallback(async (activeFilters: ProjectFilters) => {
    setLoadingProjects(true);
    setProjectsError(null);
    try {
      const res = await apiClient.listProjects(activeFilters);
      setProjectsData(res);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Failed to load infrastructure projects.";
      setProjectsError(message);
      setBanner({ type: "error", text: message });
    } finally {
      setLoadingProjects(false);
    }
  }, []);

  useEffect(() => {
    const base =
      import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";
    fetch(`${base}/auth/status`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data && data.auth_enabled && !data.authenticated) {
          setAuthRequired(true);
        }
      })
      .catch(() => {})
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    loadDashboardOverview().catch((err) => {
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to connect to backend API.",
      });
    });
  }, [loadDashboardOverview]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      loadProjects(filters);
    }, 150);
    return () => window.clearTimeout(timer);
  }, [filters, loadProjects]);

  const handleFilterChange = (patch: Partial<ProjectFilters>, scrollToTable = false) => {
    setFilters((prev) => ({ ...prev, ...patch }));
    if (scrollToTable) {
      window.setTimeout(() => {
        projectsTableRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    }
  };

  const handleSelectProject = async (item: InfrastructureProjectListItem | number) => {
    const projectId = typeof item === "number" ? item : item.id;
    setLoadingDetail(true);
    setSelectedProject(null);
    try {
      const detail = await apiClient.getProjectDetail(projectId);
      setSelectedProject(detail);
    } catch (err) {
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to load project detail.",
      });
    } finally { 
      setLoadingDetail(false);
    }
  };

  const handleTriggerResearch = async (selectedLocs: string[], adminKey: string) => {
    if (isSubmittingResearchRef.current || isRunningResearch) {
      return;
    }
    if (!adminKey) {
      setTriggerState("failed");
      setBanner({
        type: "error",
        text: "Enter the Session Automation Admin Key inside the confirmation dialog to launch a ₹50-capped run.",
      });
      return;
    }

    isSubmittingResearchRef.current = true;
    setIsRunningResearch(true);
    setTriggerState("in_progress");
    const idempotencyKey =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? `manual-ui-${crypto.randomUUID()}`
        : `manual-ui-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;

    const scopeLabel =
      selectedLocs.length > 0
        ? `${selectedLocs.length} selected corridor(s)`
        : "12 active corridors";

    setBanner({
      type: "success",
      text: `Starting single Astra request manual research (${scopeLabel}, ₹50 hard budget cap)...`,
    });
    try {
      const startRes = await apiClient.startManualSingleResearch(adminKey, {
        locations: selectedLocs.length > 0 ? selectedLocs : undefined,
        idempotency_key: idempotencyKey,
        background: true,
        generate_reports: true,
        send_email: false,
      });
      let execItem = startRes.execution;

      setBanner({
        type: "success",
        text: `Execution #${execItem.id} queued (1 Request · ₹50 Cap). Monitoring research progress...`,
      });

      while (["scheduled", "queued", "running"].includes(execItem.status)) {
        const processingStages = [
          "evidence_validation",
          "database_update",
          "report_generation",
          "consolidated_report",
        ];
        if (execItem.current_stage && processingStages.includes(execItem.current_stage)) {
          setTriggerState("processing_results");
        } else {
          setTriggerState("in_progress");
        }
        await new Promise((resolve) => window.setTimeout(resolve, 3000));
        execItem = await apiClient.getAutomationExecution(execItem.id);
      }

      setTriggerState("processing_results");
      await Promise.all([loadDashboardOverview(), loadProjects(filters)]);
      const costInr = execItem.actual_cost_inr || execItem.estimated_cost_inr;
      const isFailure =
        execItem.status === "failed" || execItem.status === "budget_exhausted";
      setTriggerState(isFailure ? "failed" : "completed");
      setBanner({
        type: isFailure ? "error" : "success",
        text: isFailure
          ? `Execution #${execItem.id} ${execItem.status}: ${
              execItem.error_message || execItem.budget_stop_reason || "Stopped cleanly"
            }`
          : `Execution #${execItem.id} ${execItem.status} (Astra Req: ${
              execItem.astra_requests_used ?? 0
            }/1${costInr ? `, Est ₹${costInr}` : ""}): ${execItem.projects_discovered} discovered, ${
              execItem.projects_created
            } created, ${execItem.projects_updated} updated.`,
      });
    } catch (err) {
      setTriggerState("failed");
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to trigger single-request research.",
      });
    } finally {
      isSubmittingResearchRef.current = false;
      setIsRunningResearch(false);
    }
  };

  const handleAddLocation = async (payload: {
    name: string;
    district?: string;
    corridor?: string;
    priority?: number;
  }) => {
    await apiClient.createLocation(payload);
    await loadDashboardOverview();
  };

  const handleToggleLocation = async (loc: MonitoredLocation) => {
    await apiClient.updateLocation(loc.id, { is_active: !loc.is_active });
    await loadDashboardOverview();
  };

  const activeCorridorsCount = locations.filter((l) => l.is_active).length;
  const activeMeta = MODULE_META[activeModule];

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-ss-bg text-xs text-slate-500">
        Loading StepsStone Intelligence Platform...
      </div>
    );
  }

  if (authRequired) {
    return (
      <LoginPage
        onSuccess={() => {
          setAuthRequired(false);
          loadDashboardOverview();
        }}
      />
    );
  }

  return (
    <div className="flex min-h-screen bg-ss-bg text-ss-ink">
      <SidebarNav
        activeModule={activeModule}
        onSelectModule={setActiveModule}
        activeSearchPage={activeSearchPage}
        onSelectSearchPage={setActiveSearchPage}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        activeCorridorsCount={activeCorridorsCount}
        onOpenLocationsModal={() => setLocationsModalOpen(true)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Compact Command Top Bar */}
        <header className="sticky top-0 z-20 border-b border-ss-border bg-white/95 backdrop-blur">
          <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileSidebarOpen(true)}
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-ss-border bg-white text-ss-ink hover:bg-ss-bg lg:hidden"
                aria-label="Open navigation menu"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <h1 className="truncate font-display text-base font-bold tracking-tight text-ss-ink sm:text-lg">
                  {activeMeta.title}
                </h1>
                <p className="truncate text-xs text-slate-500">{activeMeta.subtitle}</p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => setLocationsModalOpen(true)}
                className="hidden items-center gap-1.5 rounded-xl border border-ss-border bg-white px-3 py-2 text-xs font-semibold text-ss-ink transition hover:border-ss-primary/30 hover:bg-ss-primary-soft sm:inline-flex"
              >
                <MapPin className="h-3.5 w-3.5 text-ss-primary" />
                Corridors ({activeCorridorsCount})
              </button>
              {activeModule === "infrastructure" && (
                <button
                  type="button"
                  onClick={() => {
                    loadDashboardOverview();
                    loadProjects(filters);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-ss-border bg-white px-3 py-2 text-xs font-semibold text-ss-ink transition hover:bg-ss-bg"
                >
                  <RefreshCw className="h-3.5 w-3.5 text-ss-primary" />
                  <span className="hidden sm:inline">Refresh</span>
                </button>
              )}
            </div>
          </div>
        </header>

        {/* Main Workspace */}
        <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-6 px-4 py-6 sm:px-6 lg:px-8">
          <Suspense
            fallback={
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
                Loading module...
              </div>
            }
          >
            {activeModule === "search" ? (
              <SearchIntelligenceView
                activePage={activeSearchPage}
                onSelectPage={setActiveSearchPage}
              />
            ) : activeModule === "automation" ? (
              <AutomationControlCentreView />
            ) : (
            <>
              {banner && (
                <div
                  className={`flex items-start justify-between gap-3 rounded-2xl border px-4 py-3 text-xs font-medium shadow-ss-card ${
                    banner.type === "error"
                      ? "border-rose-200 bg-rose-50 text-rose-800"
                      : "border-ss-primary/25 bg-ss-primary-soft text-ss-primary"
                  }`}
                >
                  <div className="flex items-center gap-2">
                    {banner.type === "error" ? (
                      <AlertCircle className="h-4 w-4 shrink-0" />
                    ) : (
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                    )}
                    <span>{banner.text}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setBanner(null)}
                    className="shrink-0 text-xs font-semibold underline opacity-80 hover:opacity-100"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* 1. Consolidated Research Control Bar */}
              <LatestResearchCard
                latestRun={runs[0] || summary?.latest_run || null}
                runs={runs}
                locations={locations}
                autoStatus={autoStatus}
                isRunning={isRunningResearch}
                executionState={triggerState}
                onTriggerResearch={handleTriggerResearch}
              />

              {/* 2. Single-Row 6 Primary KPI Cards (display-only counts) */}
              <SummaryCards
                summary={summary}
                activeCorridorsCount={activeCorridorsCount}
              />

              {/* 3. Interactive Recharts Analytics */}
              {overviewData && (
                <InfrastructureAnalyticsCharts
                  data={overviewData}
                  onFilterCategory={(category) =>
                    handleFilterChange(
                      { category: filters.category === category ? "" : category, page: 1 },
                      true
                    )
                  }
                  onFilterStatus={(status) =>
                    handleFilterChange(
                      { status: filters.status === status ? "" : status, page: 1 },
                      true
                    )
                  }
                  onFilterVerification={(verification_status) =>
                    handleFilterChange(
                      {
                        verification_status:
                          filters.verification_status === verification_status
                            ? ""
                            : verification_status,
                        page: 1,
                      },
                      true
                    )
                  }
                  onSelectLocation={(location) =>
                    handleFilterChange(
                      { location: filters.location === location ? "" : location, page: 1 },
                      true
                    )
                  }
                />
              )}

              {/* 5. Redesigned Infrastructure Project Table */}
              <div ref={projectsTableRef} className="scroll-mt-20">
                <ProjectTable
                  data={projectsData}
                  loading={loadingProjects}
                  error={projectsError}
                  filters={filters}
                  locations={locations}
                  onFilterChange={(patch) => handleFilterChange(patch, false)}
                  onResetFilters={() => setFilters(INITIAL_FILTERS)}
                  onSelectProject={handleSelectProject}
                />
              </div>
            </>
            )}
          </Suspense>
        </main>
      </div>

      <ProjectDetailDrawer
        project={selectedProject}
        loading={loadingDetail}
        onClose={() => {
          setSelectedProject(null);
          setLoadingDetail(false);
        }}
      />

      <LocationsModal
        open={locationsModalOpen}
        locations={locations}
        onClose={() => setLocationsModalOpen(false)}
        onAddLocation={handleAddLocation}
        onToggleLocation={handleToggleLocation}
      />
    </div>
  );
}

export default App;
