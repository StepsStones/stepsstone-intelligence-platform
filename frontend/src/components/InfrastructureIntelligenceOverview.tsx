import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  ChevronDown,
  ChevronUp,
  Compass,
  Cpu,
  ExternalLink,
  Factory,
  HeartHandshake,
  Home,
  Landmark,
  MapPin,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import type {
  ControlCentreMetrics,
  InfrastructureIntelligenceOverviewResponse,
  InfrastructureProjectListItem,
} from "../types/intelligence";
import { detectPotentialDuplicateClusters } from "../utils/dataQualityAudit";

interface InfrastructureIntelligenceOverviewProps {
  data: InfrastructureIntelligenceOverviewResponse | null;
  loading: boolean;
  error: string | null;
  controlCentre: ControlCentreMetrics | null;
  allProjects: InfrastructureProjectListItem[];
  onSelectProject: (projectId: number) => void;
  onFilterByLocation: (locationName: string) => void;
  onFilterByStatus: (status: string) => void;
  activeCorridorFocus?: string | null;
}

type ExecutiveTab = "briefing" | "corridors" | "quality";

export const InfrastructureIntelligenceOverview: React.FC<
  InfrastructureIntelligenceOverviewProps
> = ({
  data,
  loading,
  error,
  controlCentre,
  allProjects,
  onSelectProject,
  onFilterByLocation,
  onFilterByStatus,
  activeCorridorFocus,
}) => {
  const [activeTab, setActiveTab] = useState<ExecutiveTab>("briefing");
  const [selectedLoc, setSelectedLoc] = useState<string | null>(null);
  const [showTechnicalMeta, setShowTechnicalMeta] = useState(false);

  const duplicateClusters = useMemo(
    () => detectPotentialDuplicateClusters(allProjects),
    [allProjects]
  );

  const conflictingClustersCount = duplicateClusters.filter((c) => c.hasStatusConflict).length;

  const effectiveSelectedLoc =
    activeCorridorFocus ||
    selectedLoc ||
    data?.location_impact_analysis?.[0]?.location_name ||
    null;

  if (loading) {
    return (
      <section className="rounded-2xl border border-ss-border bg-white p-5 shadow-[0_1px_2px_rgba(23,43,58,0.04)]">
        <div className="h-5 w-72 animate-pulse rounded bg-slate-200" />
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-24 animate-pulse rounded-xl bg-slate-100" />
          ))}
        </div>
      </section>
    );
  }

  if (error || !data) {
    return (
      <section className="rounded-2xl border border-rose-200 bg-rose-50/70 p-4 text-xs text-rose-800">
        {error || "Executive infrastructure intelligence is currently unavailable."}
      </section>
    );
  }

  const pm = data.portfolio_metrics || {};
  const cyc = data.cycle_metrics || {};
  const relDist = data.charts?.business_relevance_distribution || [];
  const activeLocationProfile =
    data.location_impact_analysis.find((l) => l.location_name === effectiveSelectedLoc) ||
    data.location_impact_analysis[0] ||
    null;

  // Dynamic factual AI Executive Summary from verified backend metrics
  const topCorridorSummary = data.location_impact_analysis
    .slice()
    .sort((a, b) => b.direct_scope_count - a.direct_scope_count)
    .slice(0, 3)
    .map((l) => `${l.location_name} (${l.direct_scope_count} direct)`)
    .join(", ");

  const highRelCount = relDist.find((r) => r.label === "High")?.value ?? 0;
  const awaitingApprovalCount =
    data.charts?.status_distribution?.find((s) => s.label === "awaiting_approval")?.value ?? 0;
  const proposedCount =
    data.charts?.status_distribution?.find((s) => s.label === "proposed")?.value ?? 0;

  return (
    <section
      aria-label="Executive Intelligence"
      className="overflow-hidden rounded-2xl border border-ss-border bg-white shadow-[0_1px_2px_rgba(23,43,58,0.04)]"
    >
      {/* Clean Executive Header */}
      <div className="flex flex-col justify-between gap-3 border-b border-ss-border bg-white px-5 py-4 lg:flex-row lg:items-center">
        <div>
          <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-wider text-ss-primary">
            <Sparkles className="h-3.5 w-3.5 text-ss-accent" />
            <span>Executive Intelligence Brief</span>
          </div>
          <h2 className="font-display mt-0.5 text-base font-bold text-ss-ink sm:text-lg">
            Chennai Corridor Synthesis, Watchlist &amp; Governance
          </h2>
        </div>

        {/* Clean Segmented Switcher */}
        <div
          role="tablist"
          aria-label="Executive Intelligence views"
          className="inline-flex flex-wrap rounded-xl border border-ss-border bg-[#F5F7F9] p-1 text-xs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "briefing"}
            onClick={() => setActiveTab("briefing")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition ${
              activeTab === "briefing"
                ? "bg-ss-primary text-white shadow-sm"
                : "text-ss-muted hover:text-ss-ink"
            }`}
          >
            <TrendingUp className="h-3.5 w-3.5" />
            <span>Summary &amp; Watchlist</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "corridors"}
            onClick={() => setActiveTab("corridors")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition ${
              activeTab === "corridors"
                ? "bg-ss-primary text-white shadow-sm"
                : "text-ss-muted hover:text-ss-ink"
            }`}
          >
            <Compass className="h-3.5 w-3.5" />
            <span>12-Corridor Opportunities</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "quality"}
            onClick={() => setActiveTab("quality")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-semibold transition ${
              activeTab === "quality"
                ? "bg-ss-primary text-white shadow-sm"
                : "text-ss-muted hover:text-ss-ink"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            <span>Risks &amp; Data Quality</span>
            {(duplicateClusters.length > 0 || (pm.without_official_source ?? 0) > 0) && (
              <span
                className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                  activeTab === "quality"
                    ? "bg-white/20 text-white"
                    : "bg-[#FDF3E7] text-[#9A5513]"
                }`}
              >
                {duplicateClusters.length}
              </span>
            )}
          </button>
        </div>
      </div>

      <div className="p-5">
        {activeTab === "briefing" && (
          <div className="space-y-5">
            {/* AI Executive Summary + Relevance Strip */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <div className="rounded-xl border border-ss-primary/20 bg-[#F4F8F6] p-4 lg:col-span-8">
                <div className="text-[11px] font-bold uppercase tracking-wider text-ss-primary">
                  AI Executive Summary (Evidence-Grounded)
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ss-ink">
                  Verified records across{" "}
                  <strong>{pm.monitored_locations ?? 12} Chennai growth corridors</strong> show
                  highest direct project concentration in{" "}
                  <strong>{topCorridorSummary || "key corridors"}</strong>.{" "}
                  <strong>{highRelCount}</strong> projects hold High StepsStone corridor relevance
                  based on proximity and connectivity—no speculative price appreciation is
                  projected. <strong>{awaitingApprovalCount}</strong> initiatives await formal
                  approval and <strong>{proposedCount}</strong> remain at proposal stage, while{" "}
                  <strong>{pm.without_official_source ?? 0}</strong> records still lack a
                  project-specific primary official document.
                </p>

                {data.growth_corridor_intelligence.length > 0 && (
                  <ul className="mt-3 space-y-1.5 border-t border-ss-primary/15 pt-2.5 text-xs text-ss-ink">
                    {data.growth_corridor_intelligence.slice(0, 4).map((bullet, idx) => (
                      <li key={idx} className="flex items-start gap-2">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-ss-primary" />
                        <span>{bullet}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Concise Relevance Breakdown + Approval Watch Summary */}
              <div className="flex flex-col justify-between rounded-xl border border-ss-border bg-[#F8FAFB] p-4 lg:col-span-4">
                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-ss-muted">
                    StepsStone Business Relevance Mix
                  </div>
                  <div className="mt-2.5 grid grid-cols-2 gap-2">
                    {relDist.map((item) => (
                      <div
                        key={item.label}
                        className="rounded-xl border border-ss-border bg-white px-3 py-2"
                      >
                        <div className="font-display text-lg font-bold tabular-nums text-ss-ink">
                          {item.value}
                        </div>
                        <div className="text-[11px] font-medium text-ss-muted">
                          {item.label} Relevance
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-2 border-t border-ss-border pt-3">
                  <button
                    type="button"
                    onClick={() => onFilterByStatus("awaiting_approval")}
                    className="rounded-lg border border-[#E88B32]/40 bg-[#FDF3E7] px-2.5 py-1 text-[11px] font-semibold text-[#9A5513] hover:bg-[#fbe8cf]"
                  >
                    Filter Awaiting Approval ({awaitingApprovalCount})
                  </button>
                  <button
                    type="button"
                    onClick={() => onFilterByStatus("proposed")}
                    className="rounded-lg border border-ss-border bg-white px-2.5 py-1 text-[11px] font-semibold text-ss-ink hover:bg-slate-100"
                  >
                    Filter Proposed ({proposedCount})
                  </button>
                </div>
              </div>
            </div>

            {/* 5 StepsStone Strategic Real-Estate Impact Pillars */}
            <div>
              <h3 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-ss-muted">
                StepsStone Strategic Corridor Implications (Non-Speculative)
              </h3>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-xl border border-ss-border bg-white p-3.5 text-xs space-y-1">
                  <div className="flex items-center gap-1.5 font-bold text-ss-ink">
                    <Home className="h-4 w-4 text-ss-primary" />
                    <span>Residential Plots</span>
                  </div>
                  <p className="leading-relaxed text-ss-muted">
                    {data.business_opportunity_intelligence.residential_plots}
                  </p>
                </div>

                <div className="rounded-xl border border-ss-border bg-white p-3.5 text-xs space-y-1">
                  <div className="flex items-center gap-1.5 font-bold text-ss-ink">
                    <Building2 className="h-4 w-4 text-sky-700" />
                    <span>Apartment Developments</span>
                  </div>
                  <p className="leading-relaxed text-ss-muted">
                    {data.business_opportunity_intelligence.apartments}
                  </p>
                </div>

                <div className="rounded-xl border border-ss-border bg-white p-3.5 text-xs space-y-1">
                  <div className="flex items-center gap-1.5 font-bold text-ss-ink">
                    <HeartHandshake className="h-4 w-4 text-emerald-700" />
                    <span>Senior Living / Aalam</span>
                  </div>
                  <p className="leading-relaxed text-ss-muted">
                    {data.business_opportunity_intelligence.senior_living_aalam}
                  </p>
                </div>

                <div className="rounded-xl border border-ss-border bg-white p-3.5 text-xs space-y-1">
                  <div className="flex items-center gap-1.5 font-bold text-ss-ink">
                    <Factory className="h-4 w-4 text-ss-accent" />
                    <span>Industrial &amp; Employment</span>
                  </div>
                  <p className="leading-relaxed text-ss-muted">
                    {data.business_opportunity_intelligence.industrial_and_employment}
                  </p>
                </div>

                <div className="rounded-xl border border-ss-primary/25 bg-[#F4F8F6] p-3.5 text-xs space-y-1 md:col-span-2">
                  <div className="flex items-center gap-1.5 font-bold text-ss-primary">
                    <Landmark className="h-4 w-4" />
                    <span>Acquisition Guidance &amp; Verification Discipline</span>
                  </div>
                  <p className="leading-relaxed text-ss-ink">
                    {data.business_opportunity_intelligence.acquisition_guidance}
                  </p>
                </div>
              </div>
            </div>

            {/* Upcoming Approval & Management Watchlist */}
            <div>
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-ss-muted">
                  Upcoming Approval &amp; Priority Development Watchlist
                </h3>
                <span className="text-[11px] text-ss-muted">
                  Recorded milestones only — click any project for full evidence audit
                </span>
              </div>

              <div className="overflow-x-auto ss-scroll rounded-xl border border-ss-border">
                <table className="min-w-full divide-y divide-ss-border text-xs">
                  <thead className="bg-[#172B3A] text-left text-[11px] font-semibold uppercase tracking-wider text-slate-100">
                    <tr>
                      <th className="px-3.5 py-2.5">Project</th>
                      <th className="px-3.5 py-2.5">Location &amp; Status</th>
                      <th className="px-3.5 py-2.5">Why It Matters to StepsStone</th>
                      <th className="px-3.5 py-2.5">Next Recorded Milestone</th>
                      <th className="px-3.5 py-2.5">Official Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {data.management_watchlist.map((w) => (
                      <tr key={w.project_id} className="hover:bg-[#F8FAFB]">
                        <td className="px-3.5 py-2.5 font-semibold">
                          <button
                            type="button"
                            onClick={() => onSelectProject(w.project_id)}
                            className="text-left text-ss-primary hover:underline"
                          >
                            #{w.project_id} {w.project_name}
                          </button>
                        </td>
                        <td className="px-3.5 py-2.5 text-ss-ink">
                          <div className="font-medium">{w.location}</div>
                          <span className="text-[11px] capitalize text-ss-muted">
                            {w.current_status.replace(/_/g, " ")}
                          </span>
                        </td>
                        <td className="max-w-xs px-3.5 py-2.5 text-ss-muted">{w.why_it_matters}</td>
                        <td className="max-w-xs px-3.5 py-2.5 text-ss-muted">{w.next_milestone}</td>
                        <td className="px-3.5 py-2.5">
                          {w.official_source_url ? (
                            <a
                              href={w.official_source_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 font-medium text-ss-primary hover:underline"
                            >
                              <span className="max-w-[180px] truncate">
                                {w.official_source_title}
                              </span>
                              <ExternalLink className="h-3 w-3 shrink-0" />
                            </a>
                          ) : (
                            <span className="text-slate-400">{w.official_source_title}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {activeTab === "corridors" && (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Corridor List */}
            <div className="grid max-h-[430px] grid-cols-1 gap-2 overflow-y-auto pr-1 ss-scroll sm:grid-cols-2 lg:col-span-5 lg:grid-cols-1">
              {data.location_impact_analysis.map((loc) => {
                const isSelected = activeLocationProfile?.location_name === loc.location_name;
                return (
                  <button
                    key={loc.location_name}
                    type="button"
                    onClick={() => setSelectedLoc(loc.location_name)}
                    className={`rounded-xl border p-3 text-left transition ${
                      isSelected
                        ? "border-ss-primary bg-[#F2F8F5] ring-1 ring-ss-primary"
                        : "border-ss-border bg-white hover:border-ss-primary/40 hover:bg-[#F8FAFB]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-bold text-ss-ink">{loc.location_name}</span>
                      <span className="rounded-full bg-[#172B3A] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                        {loc.direct_scope_count} Direct · {loc.corridor_association_count} Assoc.
                      </span>
                    </div>
                    <div className="mt-1 truncate text-[11px] text-ss-muted">
                      {loc.impact_dimensions.slice(0, 3).join(" · ") || "Regional Connectivity"}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Selected Corridor Profile */}
            <div className="lg:col-span-7">
              {activeLocationProfile && (
                <div className="space-y-4 rounded-xl border border-ss-border bg-[#F8FAFB] p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <MapPin className="h-4 w-4 text-ss-primary" />
                        <h3 className="text-base font-bold text-ss-ink">
                          {activeLocationProfile.location_name} Corridor Profile
                        </h3>
                      </div>
                      <p className="mt-0.5 text-xs text-ss-muted">
                        {activeLocationProfile.corridor} · {activeLocationProfile.project_count}{" "}
                        intersecting projects ({activeLocationProfile.direct_scope_count} Direct,{" "}
                        {activeLocationProfile.corridor_association_count} Corridor Assoc.)
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onFilterByLocation(activeLocationProfile.location_name)}
                      className="rounded-xl border border-ss-primary/30 bg-white px-3 py-1.5 text-xs font-semibold text-ss-primary hover:bg-ss-primary-soft"
                    >
                      Filter Table to {activeLocationProfile.location_name} →
                    </button>
                  </div>

                  <p className="rounded-xl border border-ss-border bg-white p-3 text-xs leading-relaxed text-ss-ink">
                    {activeLocationProfile.location_impact_narrative}
                  </p>

                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-ss-border bg-white p-3">
                      <div className="text-[11px] font-bold uppercase tracking-wide text-ss-muted">
                        Impact Dimensions
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {activeLocationProfile.impact_dimensions.map((dim) => (
                          <span
                            key={dim}
                            className="rounded-full border border-ss-primary/20 bg-ss-primary-soft px-2 py-0.5 text-[11px] font-medium text-ss-primary"
                          >
                            {dim}
                          </span>
                        ))}
                      </div>
                    </div>

                    <div className="rounded-xl border border-ss-border bg-white p-3">
                      <div className="text-[11px] font-bold uppercase tracking-wide text-ss-muted">
                        Key Authorities
                      </div>
                      <ul className="mt-1.5 space-y-1 text-xs text-ss-ink">
                        {(activeLocationProfile.important_authorities.length > 0
                          ? activeLocationProfile.important_authorities
                          : ["Authority details vary by project record"]
                        ).map((auth) => (
                          <li key={auth} className="truncate">
                            • {auth}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div>
                    <div className="mb-2 text-[11px] font-bold uppercase tracking-wide text-ss-muted">
                      Mapped Projects in {activeLocationProfile.location_name}
                    </div>
                    <div className="max-h-44 space-y-1.5 overflow-y-auto pr-1 ss-scroll">
                      {activeLocationProfile.projects.slice(0, 6).map((p) => (
                        <div
                          key={p.project_id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-ss-border bg-white px-3 py-2 text-xs"
                        >
                          <button
                            type="button"
                            onClick={() => onSelectProject(p.project_id)}
                            className="text-left font-semibold text-ss-primary hover:underline"
                          >
                            #{p.project_id} {p.project_name}
                          </button>
                          <div className="flex items-center gap-2 text-[11px]">
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-ss-ink">
                              {p.impact_classification}
                            </span>
                            <span className="capitalize text-ss-muted">
                              {p.status.replace(/_/g, " ")}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {activeLocationProfile.official_sources.length > 0 && (
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3">
                      <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide text-emerald-900">
                        <ShieldCheck className="h-3.5 w-3.5" />
                        <span>Verified Official Documents</span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-2">
                        {activeLocationProfile.official_sources.slice(0, 3).map((src, idx) => (
                          <a
                            key={`${src.url}-${idx}`}
                            href={src.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-white px-2.5 py-1 text-[11px] font-medium text-emerald-900 hover:bg-emerald-50"
                          >
                            <span className="max-w-[220px] truncate">{src.title}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === "quality" && (
          <div className="space-y-4">
            {/* Risk & Verification Summary */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-[#E88B32]/30 bg-[#FDF3E7]/60 p-3.5 text-xs">
                <div className="font-bold text-[#9A5513]">Missing Official Primary Docs</div>
                <div className="font-display mt-1 text-xl font-bold text-ss-ink">
                  {pm.without_official_source ?? 0} projects
                </div>
                <p className="mt-1 text-[11px] text-ss-muted">
                  Kept separate from stored verification status; rely on secondary reporting until
                  agency PDFs are linked.
                </p>
              </div>

              <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-3.5 text-xs">
                <div className="font-bold text-rose-900">Status &amp; Tender Uncertainties</div>
                <div className="font-display mt-1 text-xl font-bold text-ss-ink">
                  {controlCentre
                    ? `${controlCentre.conflicting_claims_total} conflicts · ${controlCentre.cancelled_tenders_count} cancelled`
                    : `${conflictingClustersCount} overlap conflicts`}
                </div>
                <p className="mt-1 text-[11px] text-ss-muted">
                  Includes claim discrepancies, verification recommendation deltas (
                  {controlCentre?.verification_discrepancy_projects_count ?? 0}), and tender events.
                </p>
              </div>

              <div className="rounded-xl border border-ss-border bg-[#F8FAFB] p-3.5 text-xs">
                <div className="font-bold text-ss-ink">Potential Duplicate Clusters</div>
                <div className="font-display mt-1 text-xl font-bold text-ss-ink">
                  {duplicateClusters.length} clusters
                </div>
                <p className="mt-1 text-[11px] text-ss-muted">
                  {conflictingClustersCount} cluster(s) show conflicting lifecycle statuses — never
                  auto-merged without scope audit.
                </p>
              </div>
            </div>

            {/* Dynamic Potential Duplicate & Conflict Table */}
            <div className="rounded-xl border border-ss-border bg-white p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-ss-accent" />
                  <h3 className="text-xs font-bold uppercase tracking-wide text-ss-ink">
                    Potential Overlapping Projects &amp; Status Conflicts (Read-Only Audit)
                  </h3>
                </div>
                <span className="text-[11px] text-ss-muted">
                  Verify project identity, package scope &amp; official evidence before merging
                </span>
              </div>

              {duplicateClusters.length === 0 ? (
                <p className="text-xs text-ss-muted">
                  No overlapping project clusters detected in the loaded records.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {duplicateClusters.map((cluster) => (
                    <div
                      key={cluster.clusterKey}
                      className={`rounded-xl border p-3.5 text-xs ${
                        cluster.hasStatusConflict
                          ? "border-rose-200 bg-rose-50/35"
                          : "border-ss-border bg-[#F8FAFB]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold text-ss-ink">{cluster.auditNote}</span>
                        {cluster.hasStatusConflict && (
                          <span className="rounded-full border border-rose-200 bg-rose-100 px-2.5 py-0.5 text-[10px] font-bold uppercase text-rose-800">
                            Status Conflict: {cluster.distinctStatuses.join(" vs ")}
                          </span>
                        )}
                      </div>

                      <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                        {cluster.projects.map((p) => (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => onSelectProject(p.id)}
                            className="rounded-lg border border-ss-border bg-white p-2.5 text-left transition hover:border-ss-primary"
                          >
                            <div className="font-semibold text-ss-primary">
                              #{p.id} {p.project_name}
                            </div>
                            <div className="mt-1 flex flex-wrap gap-1.5 text-[10px] text-ss-muted">
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-semibold capitalize text-ss-ink">
                                {p.status.replace(/_/g, " ")}
                              </span>
                              <span>{p.category}</span>
                              <span>· {p.verification_status}</span>
                            </div>
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Collapsible Technical Metadata Footer (Moved out of primary cards per Req 4) */}
        <div className="mt-4 border-t border-ss-border pt-3">
          <button
            type="button"
            onClick={() => setShowTechnicalMeta((v) => !v)}
            className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-ss-muted hover:text-ss-ink"
          >
            <Cpu className="h-3.5 w-3.5" />
            <span>Technical Pipeline Details</span>
            {showTechnicalMeta ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>

          {showTechnicalMeta && (
            <div className="mt-2 grid grid-cols-1 gap-2 rounded-xl border border-ss-border bg-[#F8FAFB] p-3 text-[11px] text-ss-muted sm:grid-cols-3">
              <div>
                <span className="font-semibold text-ss-ink">Report Schema Version:</span>{" "}
                {data.report_version || "N/A"}
              </div>
              <div>
                <span className="font-semibold text-ss-ink">AI Summary Coverage:</span>{" "}
                {pm.stored_ai_summary_count ?? 0} stored AI ·{" "}
                {pm.database_fallback_summary_count ?? 0} deterministic DB fallback
              </div>
              <div>
                <span className="font-semibold text-ss-ink">Cycle Telemetry:</span> Last{" "}
                {cyc.last_research_date || "N/A"} · Token usage:{" "}
                {controlCentre?.token_usage_available && controlCentre.total_tokens !== null
                  ? `${controlCentre.total_tokens.toLocaleString()} tokens`
                  : "Unavailable"}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
};
