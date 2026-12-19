import React, { useState } from "react";
import {
  Activity,
  CalendarClock,
  ChevronDown,
  ChevronUp,
  Cpu,
  History,
  MapPin,
  Play,
  RefreshCw,
  Shield,
} from "lucide-react";
import type {
  AutomationStatusPayload,
  MonitoredLocation,
  ResearchRun,
  ResearchTriggerLifecycleState,
} from "../types/intelligence";
import { ResearchAuthDialog } from "./ResearchAuthDialog";

interface LatestResearchCardProps {
  latestRun: ResearchRun | null;
  runs: ResearchRun[];
  locations: MonitoredLocation[];
  autoStatus: AutomationStatusPayload | null;
  isRunning: boolean;
  executionState?: ResearchTriggerLifecycleState;
  onTriggerResearch: (selectedLocations: string[], adminKey: string) => Promise<void>;
}

const EXECUTION_STATE_BADGES: Record<
  ResearchTriggerLifecycleState,
  { label: string; classes: string }
> = {
  idle: {
    label: "Idle",
    classes: "border-slate-200 bg-slate-50 text-slate-600",
  },
  awaiting_confirmation: {
    label: "Awaiting confirmation",
    classes: "border-[#E88B32]/40 bg-[#FDF3E7] text-[#9A5513]",
  },
  in_progress: {
    label: "Research in progress",
    classes: "border-sky-200 bg-sky-50 text-sky-800",
  },
  processing_results: {
    label: "Processing results",
    classes: "border-indigo-200 bg-indigo-50 text-indigo-800",
  },
  completed: {
    label: "Completed",
    classes: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  failed: {
    label: "Failed",
    classes: "border-rose-200 bg-rose-50 text-rose-800",
  },
};

function formatDateTime(ts: string | null | undefined): string {
  if (!ts) return "Not recorded";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const LatestResearchCard: React.FC<LatestResearchCardProps> = ({
  latestRun,
  runs,
  locations,
  autoStatus,
  isRunning,
  executionState = "idle",
  onTriggerResearch,
}) => {
  const [showCorridorPicker, setShowCorridorPicker] = useState(false);
  const [selectedLocs, setSelectedLocs] = useState<string[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [showTechDetails, setShowTechDetails] = useState(false);
  const [authDialogOpen, setAuthDialogOpen] = useState(false);

  const activeCorridors = locations.filter((l) => l.is_active);
  const lastSuccessfulRun =
    runs.find((r) => r.status === "completed") || (latestRun?.status === "completed" ? latestRun : null);

  const isScheduleActive = Boolean(
    autoStatus?.schedule?.is_enabled && !autoStatus?.schedule?.is_paused
  );
  const isBusy =
    isRunning ||
    executionState === "in_progress" ||
    executionState === "processing_results";
  const effectiveState: ResearchTriggerLifecycleState = authDialogOpen
    ? "awaiting_confirmation"
    : executionState;
  const stateMeta = EXECUTION_STATE_BADGES[effectiveState];

  const toggleLocation = (name: string) => {
    setSelectedLocs((prev) =>
      prev.includes(name) ? prev.filter((item) => item !== name) : [...prev, name]
    );
  };

  const runStatusBadge = (statusVal?: string) => {
    const s = (statusVal || "").toLowerCase();
    if (s === "completed") return "border-emerald-200 bg-emerald-50 text-emerald-800";
    if (s === "running") return "border-sky-200 bg-sky-50 text-sky-800";
    if (s === "failed") return "border-rose-200 bg-rose-50 text-rose-800";
    return "border-slate-200 bg-slate-100 text-slate-700";
  };

  return (
    <section
      aria-label="Research Control Bar"
      className="rounded-2xl border border-ss-border bg-white p-4 shadow-[0_1px_2px_rgba(23,43,58,0.04)]"
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Left: Structured Status & Telemetry */}
        <div className="flex min-w-0 flex-1 items-start gap-3">
          <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ss-primary-soft text-ss-primary">
            <Activity className="h-4 w-4" />
          </span>

          <div className="min-w-0 flex-1 space-y-2">
            {/* Title + Run Status */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold text-ss-ink sm:text-[13px]">
                {lastSuccessfulRun
                  ? `Last Successful Research: ${formatDateTime(
                      lastSuccessfulRun.completed_at || lastSuccessfulRun.started_at
                    )}`
                  : "No Completed Research Run Yet"}
              </span>
              {latestRun && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold capitalize ${runStatusBadge(
                    latestRun.status
                  )}`}
                >
                  Run #{latestRun.id}: {latestRun.status.replace(/_/g, " ")}
                </span>
              )}
            </div>

            {/* Metrics + Guardrail Pills */}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px]">
              {latestRun ? (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ss-muted">
                  <span>
                    Discovered:{" "}
                    <strong className="font-semibold text-ss-ink tabular-nums">
                      {latestRun.projects_discovered}
                    </strong>
                  </span>
                  <span className="text-slate-300">·</span>
                  <span>
                    Created:{" "}
                    <strong className="font-semibold text-emerald-700 tabular-nums">
                      {latestRun.projects_created}
                    </strong>
                  </span>
                  <span className="text-slate-300">·</span>
                  <span>
                    Updated:{" "}
                    <strong className="font-semibold text-ss-primary tabular-nums">
                      {latestRun.projects_updated}
                    </strong>
                  </span>
                  <span className="text-slate-300">·</span>
                  <span>
                    Duplicates Skipped:{" "}
                    <strong className="font-semibold text-ss-ink tabular-nums">
                      {latestRun.duplicates_skipped}
                    </strong>
                  </span>
                </div>
              ) : (
                <span className="text-ss-muted">
                  Trigger a single-request AI scan across Chennai growth corridors.
                </span>
              )}

              <div className="flex flex-wrap items-center gap-1.5">
                <span className="inline-flex items-center gap-1 rounded-full border border-ss-primary/20 bg-ss-primary-soft px-2.5 py-0.5 text-[11px] font-semibold text-ss-primary">
                  <Shield className="h-3 w-3" />₹50 Request Cap
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                    isScheduleActive
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-[#E88B32]/30 bg-[#FDF3E7] text-[#9A5513]"
                  }`}
                >
                  <CalendarClock className="h-3 w-3" />
                  {isScheduleActive
                    ? `Schedule Active (${autoStatus?.schedule?.interval_days ?? 15}d)`
                    : "Schedule Paused"}
                </span>
                {effectiveState !== "idle" && (
                  <span
                    data-testid="research-trigger-state"
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${stateMeta.classes}`}
                  >
                    {isBusy && <RefreshCw className="h-3 w-3 animate-spin" />}
                    {stateMeta.label}
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Right: Single-Row Aligned Operational Controls */}
        <div className="flex shrink-0 flex-wrap items-center gap-2 lg:flex-nowrap">
          <button
            type="button"
            disabled={isBusy}
            onClick={() => setShowCorridorPicker((v) => !v)}
            className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-xl border border-ss-border bg-[#F8FAFB] px-3 text-xs font-semibold text-ss-ink transition hover:border-ss-primary/40 hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
          >
            <MapPin className="h-3.5 w-3.5 text-ss-primary" />
            <span>
              {selectedLocs.length > 0
                ? `${selectedLocs.length} Selected Corridor${selectedLocs.length > 1 ? "s" : ""}`
                : `All Corridors (${activeCorridors.length})`}
            </span>
          </button>

          <button
            type="button"
            disabled={isBusy || authDialogOpen}
            onClick={() => setAuthDialogOpen(true)}
            className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-xl bg-ss-primary px-4 text-xs font-semibold text-white shadow-sm transition hover:bg-ss-primary-dark disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isBusy ? (
              <>
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                {effectiveState === "processing_results"
                  ? "Processing Results..."
                  : "Research in Progress..."}
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" />
                Run Infrastructure Research
              </>
            )}
          </button>

          {runs.length > 0 && (
            <button
              type="button"
              onClick={() => setShowHistory((v) => !v)}
              className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-xl border border-ss-border bg-white px-3 text-xs font-semibold text-ss-ink transition hover:bg-slate-50"
            >
              <History className="h-3.5 w-3.5 text-ss-muted" />
              <span>History ({runs.length})</span>
              {showHistory ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>
          )}
        </div>
      </div>

      {/* Expandable Corridor Selector */}
      {showCorridorPicker && (
        <div className="mt-3 rounded-xl border border-ss-border bg-[#F8FAFB] p-3.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-ss-ink">
              Select target corridors (leave empty to scan all {activeCorridors.length} corridors):
            </span>
            {selectedLocs.length > 0 && (
              <button
                type="button"
                onClick={() => setSelectedLocs([])}
                className="text-xs font-semibold text-ss-primary hover:underline"
              >
                Reset to All Corridors
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {activeCorridors.map((loc) => {
              const active = selectedLocs.includes(loc.name);
              return (
                <button
                  key={loc.id}
                  type="button"
                  onClick={() => toggleLocation(loc.name)}
                  className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                    active
                      ? "border-ss-primary bg-ss-primary text-white"
                      : "border-ss-border bg-white text-ss-ink hover:border-ss-primary/50"
                  }`}
                >
                  {loc.name}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Expandable Research History + Technical Details Drawer */}
      {showHistory && runs.length > 0 && (
        <div className="mt-3 space-y-2.5 border-t border-ss-border pt-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wide text-ss-muted">
              Recent Infrastructure Research Runs
            </span>
            <button
              type="button"
              onClick={() => setShowTechDetails((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg border border-ss-border bg-[#F8FAFB] px-2.5 py-1 text-[11px] font-semibold text-ss-muted hover:text-ss-ink"
            >
              <Cpu className="h-3 w-3" />
              {showTechDetails ? "Hide Technical Metadata" : "Show Technical Metadata"}
            </button>
          </div>

          <div className="overflow-x-auto ss-scroll rounded-xl border border-ss-border">
            <table className="min-w-full divide-y divide-ss-border text-left text-xs">
              <thead className="bg-[#F8FAFB] text-[11px] font-semibold uppercase tracking-wider text-ss-muted">
                <tr>
                  <th className="px-3 py-2">Run</th>
                  <th className="px-3 py-2">Trigger</th>
                  <th className="px-3 py-2">Status</th>
                  {showTechDetails && <th className="px-3 py-2">AI Model &amp; Scope</th>}
                  <th className="px-3 py-2">Discovered / Created / Updated / Skipped</th>
                  <th className="px-3 py-2">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white text-ss-ink">
                {runs.slice(0, 8).map((r) => (
                  <tr key={r.id}>
                    <td className="px-3 py-2 font-semibold">#{r.id}</td>
                    <td className="px-3 py-2 capitalize">{r.trigger_type}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${runStatusBadge(
                          r.status
                        )}`}
                      >
                        {r.status.replace(/_/g, " ")}
                      </span>
                    </td>
                    {showTechDetails && (
                      <td className="px-3 py-2 font-mono text-[11px] text-ss-muted">
                        {r.model_used || "Not recorded"}
                        {r.target_locations && r.target_locations.length > 0
                          ? ` (${r.target_locations.length} loc)`
                          : " (All)"}
                      </td>
                    )}
                    <td className="px-3 py-2 tabular-nums">
                      {r.projects_discovered} / {r.projects_created} / {r.projects_updated} /{" "}
                      {r.duplicates_skipped}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-ss-muted">
                      {formatDateTime(r.started_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <ResearchAuthDialog
        open={authDialogOpen}
        selectedLocations={selectedLocs}
        activeCorridorsCount={activeCorridors.length}
        isRunning={isBusy}
        onClose={() => setAuthDialogOpen(false)}
        onConfirm={async (key) => {
          await onTriggerResearch(selectedLocs, key);
          setShowCorridorPicker(false);
        }}
      />
    </section>
  );
};
