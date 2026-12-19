import React from "react";
import {
  AlertTriangle,
  Building2,
  Compass,
  ExternalLink,
  Gavel,
  History,
  MapPin,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  X,
} from "lucide-react";
import type { InfrastructureProjectDetail } from "../types/intelligence";
import {
  ChainageStatusBadge,
  ConfidenceBadge,
  ConflictBadge,
  ProjectStatusBadge,
  SourceSupportBadge,
  TenderStatusBadge,
  VerificationBadge,
} from "./StatusBadges";

interface ProjectDetailDrawerProps {
  project: InfrastructureProjectDetail | null;
  loading: boolean;
  onClose: () => void;
}

export const ProjectDetailDrawer: React.FC<ProjectDetailDrawerProps> = ({
  project,
  loading,
  onClose,
}) => {
  if (!project && !loading) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-3xl flex-col bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div className="pr-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-brand-600">
              {project?.category || "Infrastructure Intelligence"}
            </p>
            <h2 className="mt-1 text-lg font-bold text-slate-900">
              {loading ? "Loading project details..." : project?.project_name}
            </h2>
            {project && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <ProjectStatusBadge status={project.status} />
                <TenderStatusBadge tenderStatus={project.latest_tender_status} />
                <VerificationBadge status={project.verification_status} />
                <SourceSupportBadge
                  officialCount={project.official_sources_count ?? 0}
                  secondaryCount={project.secondary_sources_count ?? 0}
                />
                <ConflictBadge hasConflict={project.has_conflicting_claims} />
                {project.latest_ai_analysis && (
                  <ConfidenceBadge
                    level={project.latest_ai_analysis.confidence_level}
                    score={project.latest_ai_analysis.confidence_score}
                  />
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {loading || !project ? (
            <div className="py-12 text-center text-sm text-slate-500">
              Loading full intelligence report...
            </div>
          ) : (
            <>
              {/* Verified Project Metadata */}
              <div className="grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs sm:grid-cols-3">
                <div>
                  <span className="text-slate-500">Announcing Authority</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.announcing_authority || "Not specified"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">Announcement Date</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.announcement_date || "Not specified"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">Expected Completion</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.expected_completion_date || "Not specified"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">Estimated Cost</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.estimated_cost || "Not specified"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">Primary Location</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.primary_location || "Not specified"}
                  </div>
                </div>
                <div>
                  <span className="text-slate-500">District</span>
                  <div className="mt-0.5 font-semibold text-slate-900">
                    {project.district || "Not specified"}
                  </div>
                </div>
              </div>

              {project.description && (
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Project Overview
                  </h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
                    {project.description}
                  </p>
                </div>
              )}

              {/* Tender Lifecycle Timeline (only shown when tenders exist) */}
              {project.tenders && project.tenders.length > 0 && (
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Gavel className="h-4 w-4 text-sky-600" aria-hidden="true" />
                      <h3 className="text-sm font-semibold text-slate-900">
                        Tender Lifecycle Intelligence ({project.tenders.length})
                      </h3>
                    </div>
                    <span className="text-[11px] font-medium text-slate-500">
                      Project status ({project.status}) is tracked independently from tender status
                    </span>
                  </div>
                  <div className="mt-2.5 space-y-3">
                    {project.tenders.map((t) => (
                      <div
                        key={t.id}
                        className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold text-slate-900">
                            {t.tender_title}
                          </span>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <TenderStatusBadge tenderStatus={t.tender_status} />
                            {t.is_official_tender_record ? (
                              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                                <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
                                <span>Official Tender Evidence</span>
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                                <ShieldAlert className="h-3 w-3 shrink-0" aria-hidden="true" />
                                <span>Unverified Secondary Lead</span>
                              </span>
                            )}
                          </div>
                        </div>
                        {!t.is_official_tender_record && (
                          <div className="rounded border border-amber-200 bg-amber-50/70 p-2 text-[11px] text-amber-900">
                            Reported via secondary/aggregator source ({t.source_tier || "unverified"}). Treat as an unverified evidence lead until confirmed on primary CPPP / implementing-authority records.
                          </div>
                        )}
                        <div className="grid grid-cols-2 gap-2 text-[11px] text-slate-600 sm:grid-cols-3">
                          <div>
                            <span className="text-slate-400">Tender ID: </span>
                            <span className="font-medium text-slate-800">
                              {t.tender_id || t.tender_reference_number || "Not recorded"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">Value: </span>
                            <span className="font-medium text-slate-800">
                              {t.tender_value || "Not available"}
                            </span>
                          </div>
                          <div>
                            <span className="text-slate-400">Published: </span>
                            <span className="font-medium text-slate-800">
                              {t.publication_date || "Not available"}
                            </span>
                          </div>
                          {t.bid_submission_deadline && (
                            <div>
                              <span className="text-slate-400">Deadline: </span>
                              <span className="font-medium text-slate-800">
                                {t.bid_submission_deadline}
                              </span>
                            </div>
                          )}
                          {t.contractor_name && (
                            <div>
                              <span className="text-slate-400">Contractor: </span>
                              <span className="font-medium text-slate-800">
                                {t.contractor_name}
                              </span>
                            </div>
                          )}
                          {t.retender_reference_id && (
                            <div>
                              <span className="text-slate-400">Re-tender ID: </span>
                              <span className="font-medium text-slate-800">
                                {t.retender_reference_id}
                              </span>
                            </div>
                          )}
                        </div>
                        {t.cancellation_reason && (
                          <div className="rounded border border-rose-200 bg-rose-50 p-2 text-[11px] text-rose-900">
                            <span className="font-semibold">
                              Cancellation / Annulment ({t.cancellation_date || "date N/A"}):{" "}
                            </span>
                            {t.cancellation_reason}
                          </div>
                        )}
                        {t.history && t.history.length > 0 && (
                          <div className="border-t border-slate-100 pt-2 space-y-1">
                            {t.history.map((th) => (
                              <div
                                key={th.id}
                                className="flex items-center justify-between text-[11px] text-slate-600"
                              >
                                <span>
                                  {th.previous_status
                                    ? `${th.previous_status} → ${th.new_status}`
                                    : th.new_status}
                                  {th.summary ? ` — ${th.summary}` : ""}
                                </span>
                                <span className="shrink-0 pl-2 text-slate-400">
                                  {th.event_date ||
                                    new Date(th.recorded_at).toLocaleDateString()}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Claim-Level Evidence */}
              {project.verification_audit &&
                project.verification_audit.evaluated_claims.length > 0 && (
                  <div>
                    <div className="flex items-center gap-2">
                      <ShieldCheck className="h-4 w-4 text-emerald-600" aria-hidden="true" />
                      <h3 className="text-sm font-semibold text-slate-900">
                        Claim-Level Evidence Verification (
                        {project.verification_audit.evaluated_claims.length})
                      </h3>
                    </div>
                    <div className="mt-2.5 space-y-2">
                      {project.verification_audit.evaluated_claims.map((cl, idx) => (
                        <div
                          key={cl.claim_id ?? idx}
                          className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-1.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-semibold uppercase text-slate-700">
                              {cl.claim_category}
                            </span>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {cl.is_conflicting && <ConflictBadge hasConflict />}
                              <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                                {cl.verification_outcome.replace(/_/g, " ")}
                              </span>
                            </div>
                          </div>
                          <p className="font-medium text-slate-900">{cl.claim_text}</p>
                          {cl.supporting_evidence && (
                            <p className="text-[11px] italic text-slate-600">
                              Excerpt: "{cl.supporting_evidence}"
                            </p>
                          )}
                          <p className="text-[11px] text-slate-500">{cl.confidence_rationale}</p>
                          <a
                            href={cl.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-brand-600 hover:underline"
                          >
                            {cl.source_organization || cl.source_url}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

              {/* Location Mappings */}
              <div>
                <div className="flex items-center gap-2">
                  <MapPin className="h-4 w-4 text-emerald-600" />
                  <h3 className="text-sm font-semibold text-slate-900">
                    StepsStone Target Location Impact
                  </h3>
                </div>
                {project.location_mappings.length > 0 ? (
                  <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    {project.location_mappings.map((m) => (
                      <div
                        key={m.id}
                        className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <span className="font-semibold text-slate-900">
                            {m.location_name}
                          </span>
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                            {m.impact_classification ||
                              (m.relevance_type === "direct"
                                ? "Direct Scope"
                                : m.relevance_type === "corridor"
                                ? "Indirect Corridor Association"
                                : "Nearby – Unconfirmed")}
                          </span>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <ChainageStatusBadge status={m.chainage_consistency_status} />
                          <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                            {m.coordinates_verified ? "Coords Verified" : "Coords Unverified"}
                          </span>
                        </div>
                        {m.chainage_notes && (
                          <div className="mt-1 text-[11px] text-amber-800">{m.chainage_notes}</div>
                        )}
                        {m.distance_note && (
                          <div className="mt-1 text-slate-600">{m.distance_note}</div>
                        )}
                        {m.impact_summary && (
                          <div className="mt-1 text-slate-500">{m.impact_summary}</div>
                        )}
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1.5 text-xs text-slate-500">
                    No direct monitored StepsStone corridor mapped yet.
                  </p>
                )}
              </div>

              {/* AI Intelligence Analysis */}
              {project.latest_ai_analysis && (
                <div className="space-y-4 rounded-xl border border-brand-100 bg-brand-50/40 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Sparkles className="h-4 w-4 text-brand-600" />
                      <h3 className="text-sm font-bold text-slate-900">
                        AI Infrastructure Intelligence Analysis
                      </h3>
                    </div>
                    <ConfidenceBadge
                      level={project.latest_ai_analysis.confidence_level}
                      score={project.latest_ai_analysis.confidence_score}
                    />
                  </div>

                  <div className="space-y-3 text-xs leading-relaxed text-slate-700">
                    <div>
                      <span className="font-semibold text-slate-900">1. Executive Summary: </span>
                      {project.latest_ai_analysis.executive_summary}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">
                        2. Infrastructure Details:{" "}
                      </span>
                      {project.latest_ai_analysis.infrastructure_details}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">3. Geographic Relevance: </span>
                      {project.latest_ai_analysis.geographic_relevance}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">4. Connectivity Benefits: </span>
                      {project.latest_ai_analysis.connectivity_benefits}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">
                        5. Nearby Real-Estate Opportunities:{" "}
                      </span>
                      {project.latest_ai_analysis.real_estate_opportunities}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">
                        6. Risks & Limitations:{" "}
                      </span>
                      {project.latest_ai_analysis.risks_and_limitations}
                    </div>
                    <div>
                      <span className="font-semibold text-slate-900">
                        7. Recommended Monitoring Action:{" "}
                      </span>
                      {project.latest_ai_analysis.recommended_monitoring_action}
                    </div>
                  </div>

                  {/* Verified Facts vs AI Assessments */}
                  <div className="grid grid-cols-1 gap-3 pt-2 md:grid-cols-2">
                    <div className="rounded-lg border border-emerald-200 bg-white p-3">
                      <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-emerald-800">
                        <ShieldCheck className="h-3.5 w-3.5" />
                        Verified Facts
                      </div>
                      <ul className="list-disc space-y-1 pl-4 text-xs text-slate-700">
                        {(project.latest_ai_analysis.verified_facts || []).map((fact, idx) => (
                          <li key={idx}>{fact}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-lg border border-amber-200 bg-white p-3">
                      <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-amber-800">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        AI-Generated Assessments
                      </div>
                      <ul className="list-disc space-y-1 pl-4 text-xs text-slate-700">
                        {(project.latest_ai_analysis.ai_assessments || []).map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div className="rounded-lg border border-slate-200 bg-white p-3 text-[11px] text-slate-500">
                    {project.latest_ai_analysis.confidence_rationale && (
                      <p className="mb-1 font-medium text-slate-600">
                        {project.latest_ai_analysis.confidence_rationale}
                      </p>
                    )}
                    <p>{project.latest_ai_analysis.disclaimer}</p>
                  </div>
                </div>
              )}

              {/* Phase 6.11 Database-Fallback Summary Disclosure (when no AIAnalysis row is stored) */}
              {!project.latest_ai_analysis && project.business_impact && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-bold text-amber-900">
                      <Sparkles className="h-4 w-4 text-amber-700" aria-hidden="true" />
                      <span>{project.business_impact.ai_summary_label}</span>
                    </div>
                    <span className="rounded-full border border-amber-300 bg-white px-2.5 py-0.5 text-[11px] font-semibold text-amber-900">
                      No AI Analysis Stored · Zero Live API Calls
                    </span>
                  </div>
                  <p className="leading-relaxed text-amber-950">
                    {project.business_impact.ai_summary_text}
                  </p>
                </div>
              )}

              {/* Phase 6.11 Project Impact Area & StepsStone Business Relevance */}
              {project.business_impact && (
                <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-bold text-slate-900">
                      <TrendingUp className="h-4 w-4 text-brand-600" aria-hidden="true" />
                      <span>Project Impact Area & StepsStone Business Relevance</span>
                    </div>
                    <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-[11px] font-semibold text-white">
                      {project.business_impact.stepsstone_relevance.classification}
                    </span>
                  </div>

                  {/* Visual Impact Scope Chain */}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div className="rounded-lg border border-slate-300 bg-slate-900 p-2.5 text-white">
                      <div className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-sky-300">
                        <Compass className="h-3 w-3" />
                        <span>Primary Scope</span>
                      </div>
                      <div className="mt-1 font-semibold leading-snug">
                        {project.business_impact.impact_area.primary_impact_location}
                      </div>
                    </div>
                    <div className="rounded-lg border border-sky-200 bg-sky-50 p-2.5">
                      <div className="text-[10px] font-bold uppercase tracking-wide text-sky-800">
                        Direct Scope ({project.business_impact.impact_area.direct_corridors.length})
                      </div>
                      <div className="mt-1 font-medium text-slate-900">
                        {project.business_impact.impact_area.direct_corridors.join(", ") || "None directly verified"}
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="text-[10px] font-bold uppercase tracking-wide text-slate-500">
                        Corridor Assoc. ({project.business_impact.impact_area.corridor_associations.length})
                      </div>
                      <div className="mt-1 font-medium text-slate-700">
                        {project.business_impact.impact_area.corridor_associations.join(", ") || "None recorded"}
                      </div>
                    </div>
                  </div>

                  <p className="text-slate-700">
                    <span className="font-semibold text-slate-900">Assessment Rationale: </span>
                    {project.business_impact.stepsstone_relevance.classification_rationale}
                  </p>

                  {/* 5 StepsStone Real Estate Dimensions */}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="font-semibold text-slate-900">1. Residential Plots</div>
                      <p className="mt-0.5 text-slate-700">
                        {project.business_impact.stepsstone_relevance.residential_plot_opportunities}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="font-semibold text-slate-900">2. Apartment Developments</div>
                      <p className="mt-0.5 text-slate-700">
                        {project.business_impact.stepsstone_relevance.apartment_development_opportunities}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="font-semibold text-slate-900">3. Senior Living / Aalam</div>
                      <p className="mt-0.5 text-slate-700">
                        {project.business_impact.stepsstone_relevance.senior_living_aalam}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-white p-2.5">
                      <div className="font-semibold text-slate-900">4. Industrial & Employment</div>
                      <p className="mt-0.5 text-slate-700">
                        {project.business_impact.stepsstone_relevance.industrial_and_employment_growth}
                      </p>
                    </div>
                    <div className="rounded-lg border border-brand-200 bg-brand-50/50 p-2.5 sm:col-span-2">
                      <div className="flex items-center gap-1.5 font-semibold text-brand-900">
                        <Building2 className="h-3.5 w-3.5" />
                        <span>5. Property Acquisition Intelligence</span>
                      </div>
                      <p className="mt-0.5 text-slate-800">
                        {project.business_impact.stepsstone_relevance.property_acquisition_intelligence}
                      </p>
                    </div>
                  </div>

                  <p className="text-[11px] text-slate-500">
                    {project.business_impact.stepsstone_relevance.disclaimer}
                  </p>
                </div>
              )}

              {/* Preserved Source Links */}
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Verified Sources & Audit Links ({project.sources.length})
                </h3>
                <div className="mt-2 space-y-2">
                  {project.sources.map((src) => (
                    <a
                      key={src.id}
                      href={src.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center justify-between rounded-lg border border-slate-200 px-3.5 py-2.5 text-xs transition hover:border-brand-400 hover:bg-slate-50"
                    >
                      <div className="min-w-0 pr-3">
                        <div className="truncate font-semibold text-slate-900">
                          {src.source_title || src.source_url}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                          <span>{src.source_domain}</span>
                          <span
                            className={`rounded px-1.5 py-0.5 font-medium ${
                              src.is_official
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-amber-50 text-amber-700"
                            }`}
                          >
                            {src.source_tier_label ||
                              (src.is_official ? "Official Source" : "Secondary / News Source")}
                          </span>
                          {src.is_syndicated_copy && (
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600">
                              Syndicated Duplicate Copy
                            </span>
                          )}
                        </div>
                      </div>
                      <ExternalLink className="h-4 w-4 shrink-0 text-brand-600" />
                    </a>
                  ))}
                </div>
              </div>

              {/* Lifecycle Events & Historical Changes */}
              {project.lifecycle_events && project.lifecycle_events.length > 0 && (
                <div>
                  <div className="flex items-center gap-2">
                    <History className="h-4 w-4 text-brand-600" aria-hidden="true" />
                    <h3 className="text-sm font-semibold text-slate-900">
                      Project Lifecycle Events ({project.lifecycle_events.length})
                    </h3>
                  </div>
                  <div className="mt-2.5 space-y-2">
                    {project.lifecycle_events.map((ev, i) => (
                      <div
                        key={ev.id ?? i}
                        className="rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-xs"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-semibold uppercase text-slate-700">
                            {ev.event_type.replace(/_/g, " ")}
                          </span>
                          <span className="text-[11px] text-slate-500">
                            {ev.event_date ||
                              (ev.recorded_at
                                ? new Date(ev.recorded_at).toLocaleDateString()
                                : "Date N/A")}
                          </span>
                        </div>
                        <p className="mt-1 text-slate-700">{ev.event_summary}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
