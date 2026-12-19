import React, { useState } from "react";
import {
  AlertCircle,
  ArrowDownUp,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  PanelRightOpen,
  RotateCcw,
  Search,
  X,
} from "lucide-react";
import type {
  InfrastructureProjectListItem,
  MonitoredLocation,
  PaginatedProjectsResponse,
  ProjectFilters,
} from "../types/intelligence";
import {
  ConflictBadge,
  ProjectStatusBadge,
  SourceSupportBadge,
  VerificationBadge,
} from "./StatusBadges";

interface ProjectTableProps {
  data: PaginatedProjectsResponse | null;
  loading: boolean;
  error?: string | null;
  filters: ProjectFilters;
  locations: MonitoredLocation[];
  onFilterChange: (patch: Partial<ProjectFilters>) => void;
  onResetFilters: () => void;
  onSelectProject: (project: InfrastructureProjectListItem) => void;
}

const CATEGORIES = [
  "Metro Rail",
  "National & State Highway",
  "Road Expansion & Flyover",
  "Airport & Aviation",
  "Railway & Suburban Rail",
  "Industrial & IT Park",
  "Industrial Parks & SIPCOT",
  "IT Parks & Technology Hubs",
  "Port & Logistics",
  "Government Development Project",
  "Water Supply & Infrastructure",
  "Urban Development",
  "Bridges & Connectivity",
  "Transport & Connectivity",
  "Other Infrastructure",
];

const STATUS_LABELS: Record<string, string> = {
  new: "Newly Announced",
  ongoing: "Ongoing",
  completed: "Completed",
  proposed: "Proposed",
  awaiting_approval: "Awaiting Approval",
};

const VERIFICATION_LABELS: Record<string, string> = {
  verified: "Verified",
  partially_verified: "Partially Verified",
  unverified: "Unverified",
};

export const ProjectTable: React.FC<ProjectTableProps> = ({
  data,
  loading,
  error,
  filters,
  locations,
  onFilterChange,
  onResetFilters,
  onSelectProject,
}) => {
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set());

  const toggleExpand = (id: number, e: React.MouseEvent) => {
    e.stopPropagation();
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleSort = (col: "project_name" | "announcement_date" | "last_researched_at") => {
    const isSame = (filters.sort_by || "last_researched_at") === col;
    const nextOrder = isSame && (filters.sort_order || "desc") === "desc" ? "asc" : "desc";
    onFilterChange({ sort_by: col, sort_order: nextOrder, page: 1 });
  };

  const activeChips: Array<{ key: keyof ProjectFilters; label: string; value: string }> = [];
  if (filters.q.trim()) activeChips.push({ key: "q", label: "Search", value: filters.q.trim() });
  if (filters.location)
    activeChips.push({ key: "location", label: "Corridor", value: filters.location });
  if (filters.category)
    activeChips.push({ key: "category", label: "Category", value: filters.category });
  if (filters.status)
    activeChips.push({
      key: "status",
      label: "Status",
      value: STATUS_LABELS[filters.status] || filters.status,
    });
  if (filters.verification_status)
    activeChips.push({
      key: "verification_status",
      label: "Verification",
      value:
        VERIFICATION_LABELS[filters.verification_status] || filters.verification_status,
    });

  const hasActiveFilters = activeChips.length > 0;
  const activeSortBy = filters.sort_by || "last_researched_at";
  const activeSortOrder = filters.sort_order || "desc";

  return (
    <section
      aria-label="Infrastructure Projects Directory"
      className="overflow-hidden rounded-2xl border border-ss-border bg-white shadow-[0_1px_2px_rgba(23,43,58,0.04)]"
    >
      {/* Header + Search + Filters */}
      <div className="border-b border-ss-border p-4 sm:p-5">
        <div className="mb-3 flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
          <div>
            <h2 className="font-display text-base font-bold text-ss-ink">
              Infrastructure Projects Directory
            </h2>
            <p className="text-xs text-ss-muted">
              Expand any row for authority, cost, corridor notes &amp; links, or open the full
              intelligence drawer.
            </p>
          </div>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={onResetFilters}
              className="inline-flex items-center gap-1.5 self-start rounded-xl border border-ss-border bg-[#F8FAFB] px-3 py-1.5 text-xs font-semibold text-ss-ink transition hover:bg-slate-100 sm:self-auto"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Clear All Filters
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-12">
          <div className="relative lg:col-span-4">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={filters.q}
              onChange={(e) => onFilterChange({ q: e.target.value, page: 1 })}
              placeholder="Search project, authority (CMRL, NHAI), or location..."
              aria-label="Search infrastructure projects"
              className="h-9 w-full rounded-xl border border-slate-300 bg-white pl-9 pr-3 text-xs text-ss-ink placeholder-slate-400 focus:border-ss-primary focus:outline-none focus:ring-1 focus:ring-ss-primary"
            />
          </div>

          <select
            aria-label="Filter by location"
            value={filters.location}
            onChange={(e) => onFilterChange({ location: e.target.value, page: 1 })}
            className="h-9 rounded-xl border border-slate-300 bg-white px-3 text-xs text-ss-ink focus:border-ss-primary focus:outline-none lg:col-span-2"
          >
            <option value="">All Corridors</option>
            {locations.map((loc) => (
              <option key={loc.id} value={loc.name}>
                {loc.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by category"
            value={filters.category}
            onChange={(e) => onFilterChange({ category: e.target.value, page: 1 })}
            className="h-9 rounded-xl border border-slate-300 bg-white px-3 text-xs text-ss-ink focus:border-ss-primary focus:outline-none lg:col-span-2"
          >
            <option value="">All Categories</option>
            {CATEGORIES.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by project status"
            value={filters.status}
            onChange={(e) => onFilterChange({ status: e.target.value, page: 1 })}
            className="h-9 rounded-xl border border-slate-300 bg-white px-3 text-xs text-ss-ink focus:border-ss-primary focus:outline-none lg:col-span-2"
          >
            <option value="">All Statuses</option>
            <option value="ongoing">Ongoing</option>
            <option value="proposed">Proposed</option>
            <option value="new">Newly Announced</option>
            <option value="awaiting_approval">Awaiting Approval</option>
            <option value="completed">Completed</option>
          </select>

          <select
            aria-label="Filter by verification status"
            value={filters.verification_status}
            onChange={(e) =>
              onFilterChange({ verification_status: e.target.value, page: 1 })
            }
            className="h-9 rounded-xl border border-slate-300 bg-white px-3 text-xs text-ss-ink focus:border-ss-primary focus:outline-none lg:col-span-2"
          >
            <option value="">All Verification</option>
            <option value="verified">Verified</option>
            <option value="partially_verified">Partially Verified</option>
            <option value="unverified">Unverified</option>
          </select>
        </div>

        {/* Active Filter Pills */}
        {hasActiveFilters && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-semibold text-ss-muted">Active filters:</span>
            {activeChips.map((chip) => (
              <button
                key={chip.key}
                type="button"
                onClick={() => onFilterChange({ [chip.key]: "", page: 1 })}
                className="inline-flex items-center gap-1 rounded-full border border-ss-primary/30 bg-ss-primary-soft px-2.5 py-0.5 text-[11px] font-semibold text-ss-primary transition hover:bg-brand-100"
              >
                <span>
                  {chip.label}: {chip.value}
                </span>
                <X className="h-3 w-3" />
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Error State */}
      {error && (
        <div className="flex items-center gap-2 border-b border-rose-200 bg-rose-50 px-5 py-3 text-xs font-medium text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Mobile Card List (< md) */}
      <div className="divide-y divide-ss-border md:hidden">
        {loading ? (
          <div className="space-y-3 p-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-24 animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="px-4 py-10 text-center text-xs text-ss-muted">
            No infrastructure projects match the current filters.
          </div>
        ) : (
          data.items.map((project) => {
            const isExpanded = expandedIds.has(project.id);
            return (
              <div key={project.id} className="p-4 space-y-2.5">
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectProject(project)}
                    className="text-left text-sm font-bold text-ss-ink hover:text-ss-primary"
                  >
                    {project.project_name}
                  </button>
                  <button
                    type="button"
                    onClick={(e) => toggleExpand(project.id, e)}
                    aria-label={`Expand ${project.project_name}`}
                    className="rounded-lg border border-ss-border p-1 text-ss-muted"
                  >
                    {isExpanded ? (
                      <ChevronDown className="h-4 w-4" />
                    ) : (
                      <ChevronRight className="h-4 w-4" />
                    )}
                  </button>
                </div>

                <div className="text-xs text-ss-muted">
                  {project.category} · {project.primary_location || "Chennai Region"}
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <ProjectStatusBadge status={project.status} />
                  <VerificationBadge status={project.verification_status} />
                  <SourceSupportBadge
                    officialCount={project.official_sources_count ?? 0}
                    secondaryCount={project.secondary_sources_count ?? 0}
                  />
                </div>

                {isExpanded && (
                  <div className="space-y-2 rounded-xl border border-ss-border bg-[#F8FAFB] p-3 text-xs">
                    <div>
                      <span className="font-semibold text-ss-ink">Authority:</span>{" "}
                      {project.announcing_authority || "Not specified"}
                    </div>
                    {project.estimated_cost && (
                      <div>
                        <span className="font-semibold text-ss-ink">Estimated Cost:</span>{" "}
                        {project.estimated_cost}
                      </div>
                    )}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                      {project.primary_source_url ? (
                        <a
                          href={project.primary_source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-semibold text-ss-primary hover:underline"
                        >
                          Primary Source ({project.source_count})
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="text-slate-400">No source link</span>
                      )}
                      <button
                        type="button"
                        onClick={() => onSelectProject(project)}
                        className="inline-flex items-center gap-1 font-semibold text-ss-primary"
                      >
                        <PanelRightOpen className="h-3.5 w-3.5" />
                        Open Intelligence Drawer
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Desktop Sticky-Header Table (>= md) */}
      <div className="hidden max-h-[680px] overflow-auto ss-scroll md:block">
        <table className="min-w-full divide-y divide-ss-border text-left text-xs">
          <thead className="sticky top-0 z-10 bg-[#F8FAFB] text-[11px] font-semibold uppercase tracking-wider text-ss-muted shadow-[0_1px_0_#E2E8EE]">
            <tr>
              <th className="w-10 px-3 py-3" aria-label="Expand row" />
              <th className="min-w-[260px] px-3 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort("project_name")}
                  className="inline-flex items-center gap-1 font-semibold uppercase tracking-wider hover:text-ss-ink"
                >
                  <span>Infrastructure Project</span>
                  <ArrowDownUp
                    className={`h-3 w-3 ${
                      activeSortBy === "project_name" ? "text-ss-primary" : "text-slate-400"
                    }`}
                  />
                </button>
              </th>
              <th className="px-3 py-3">Category</th>
              <th className="px-3 py-3">Primary Location</th>
              <th className="px-3 py-3">Status</th>
              <th className="px-3 py-3">Verification &amp; Docs</th>
              <th className="whitespace-nowrap px-3 py-3">
                <button
                  type="button"
                  onClick={() => toggleSort("announcement_date")}
                  className="inline-flex items-center gap-1 font-semibold uppercase tracking-wider hover:text-ss-ink"
                >
                  <span>Announced</span>
                  <ArrowDownUp
                    className={`h-3 w-3 ${
                      activeSortBy === "announcement_date" ? "text-ss-primary" : "text-slate-400"
                    }`}
                  />
                </button>
              </th>
              <th className="px-4 py-3 text-right">
                <button
                  type="button"
                  onClick={() => toggleSort("last_researched_at")}
                  className="inline-flex items-center gap-1 font-semibold uppercase tracking-wider hover:text-ss-ink"
                >
                  <span>Details</span>
                  <ArrowDownUp
                    className={`h-3 w-3 ${
                      activeSortBy === "last_researched_at" ? "text-ss-primary" : "text-slate-400"
                    }`}
                  />
                </button>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white [&_td]:align-top">
            {loading ? (
              Array.from({ length: 6 }).map((_, idx) => (
                <tr key={idx}>
                  <td colSpan={8} className="px-5 py-3">
                    <div className="h-6 animate-pulse rounded bg-slate-100" />
                  </td>
                </tr>
              ))
            ) : !data || data.items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-5 py-12 text-center text-sm text-ss-muted">
                  No infrastructure projects match the current filters.
                </td>
              </tr>
            ) : (
              data.items.map((project) => {
                const isExpanded = expandedIds.has(project.id);
                return (
                  <React.Fragment key={project.id}>
                    <tr
                      onClick={() => onSelectProject(project)}
                      className="cursor-pointer transition-colors hover:bg-[#F8FAFB]"
                    >
                      <td className="px-3 py-3.5">
                        <button
                          type="button"
                          onClick={(e) => toggleExpand(project.id, e)}
                          aria-expanded={isExpanded}
                          aria-label={`Toggle summary for ${project.project_name}`}
                          className="rounded-lg p-1 text-slate-400 hover:bg-slate-200/70 hover:text-ss-ink"
                        >
                          {isExpanded ? (
                            <ChevronDown className="h-4 w-4" />
                          ) : (
                            <ChevronRight className="h-4 w-4" />
                          )}
                        </button>
                      </td>
                      <td className="px-3 py-3.5">
                        <div className="text-[13px] font-semibold leading-snug text-ss-ink">
                          {project.project_name}
                        </div>
                        {project.district && (
                          <div className="mt-0.5 text-[11px] text-ss-muted">
                            {project.district} District
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3.5 font-medium text-ss-ink">
                        {project.category}
                      </td>
                      <td className="max-w-[220px] px-3 py-3.5 text-ss-muted">
                        {project.primary_location || "Chennai Region"}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3.5">
                        <ProjectStatusBadge status={project.status} />
                      </td>
                      <td className="px-3 py-3.5">
                        <div className="flex flex-col items-start gap-1">
                          <VerificationBadge status={project.verification_status} />
                          <SourceSupportBadge
                            officialCount={project.official_sources_count ?? 0}
                            secondaryCount={project.secondary_sources_count ?? 0}
                          />
                          <ConflictBadge hasConflict={project.has_conflicting_claims} />
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3.5 tabular-nums text-ss-muted">
                        {project.announcement_date || "Not specified"}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-right">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectProject(project);
                          }}
                          className="inline-flex items-center gap-1 rounded-lg border border-ss-border bg-white px-2.5 py-1 text-[11px] font-semibold text-ss-primary hover:border-ss-primary/40 hover:bg-ss-primary-soft"
                        >
                          <PanelRightOpen className="h-3 w-3" />
                          Inspect
                        </button>
                      </td>
                    </tr>

                    {isExpanded && (
                      <tr className="bg-[#F8FAFB]">
                        <td />
                        <td colSpan={7} className="px-4 py-3.5">
                          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                            <div>
                              <span className="text-[11px] font-semibold uppercase tracking-wide text-ss-muted">
                                Announcing Authority
                              </span>
                              <div className="mt-0.5 font-medium text-ss-ink">
                                {project.announcing_authority || "Not specified"}
                              </div>
                            </div>
                            <div>
                              <span className="text-[11px] font-semibold uppercase tracking-wide text-ss-muted">
                                Estimated Cost
                              </span>
                              <div className="mt-0.5 font-medium text-ss-ink">
                                {project.estimated_cost || "Not specified"}
                              </div>
                            </div>
                            <div>
                              <span className="text-[11px] font-semibold uppercase tracking-wide text-ss-muted">
                                Source Documents ({project.source_count})
                              </span>
                              <div className="mt-0.5">
                                {project.primary_source_url ? (
                                  <a
                                    href={project.primary_source_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 font-semibold text-ss-primary hover:underline"
                                  >
                                    Open Primary Document
                                    <ExternalLink className="h-3 w-3" />
                                  </a>
                                ) : (
                                  <span className="text-slate-400">No source link recorded</span>
                                )}
                              </div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Footer */}
      {data && data.total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ss-border bg-white px-5 py-3 text-xs text-ss-muted">
          <span>
            Page <strong className="text-ss-ink">{data.page}</strong> of{" "}
            <strong className="text-ss-ink">{data.total_pages}</strong> ·{" "}
            <strong className="text-ss-ink">{data.total}</strong> total matching projects (sorted by{" "}
            {activeSortBy.replace(/_/g, " ")} {activeSortOrder})
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={data.page <= 1}
              onClick={() => onFilterChange({ page: data.page - 1 })}
              className="rounded-xl border border-ss-border bg-white px-3 py-1.5 font-semibold text-ss-ink hover:bg-slate-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={data.page >= data.total_pages}
              onClick={() => onFilterChange({ page: data.page + 1 })}
              className="rounded-xl border border-ss-border bg-white px-3 py-1.5 font-semibold text-ss-ink hover:bg-slate-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
