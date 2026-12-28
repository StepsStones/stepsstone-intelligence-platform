import React, { useEffect, useState } from "react";
import { Compass, MapPin } from "lucide-react";
import type {
  KeywordRead,
  SearchLocationSummaryRead,
} from "../../types/searchIntelligence";
import {
  type KeywordLocationPairInsight,
  INSUFFICIENT_LABEL,
  NA_LABEL,
  formatPeriodLabel,
} from "./keywordAnalyticsUtils";
import { TrendDirectionBadge } from "./SearchOverviewCards";

interface LocationComparisonPanelProps {
  locations: SearchLocationSummaryRead[];
  keywords: KeywordRead[];
  pairInsights: KeywordLocationPairInsight[];
  selectedLocationId: string;
  onSelectLocationFilter: (locationId: string) => void;
  loading: boolean;
}

const CORRIDOR_MAP_COORDS: Record<string, { x: number; y: number; zone: string }> = {
  Poonamallee: { x: 46, y: 24, zone: "West (NH-48)" },
  Kattupakkam: { x: 54, y: 32, zone: "West" },
  Porur: { x: 65, y: 32, zone: "Inner West" },
  Sriperumbudur: { x: 26, y: 26, zone: "West Industrial" },
  Sunguvarchatram: { x: 14, y: 34, zone: "Far West Industrial" },
  Tambaram: { x: 60, y: 50, zone: "South Suburban" },
  Oragadam: { x: 30, y: 54, zone: "South-West Belt" },
  OMR: { x: 80, y: 45, zone: "IT Corridor" },
  ECR: { x: 90, y: 58, zone: "Coastal Belt" },
  Guduvanchery: { x: 55, y: 66, zone: "South (NH-32)" },
  "Maraimalai Nagar": { x: 48, y: 78, zone: "South (NH-32)" },
  Chengalpattu: { x: 40, y: 90, zone: "South Growth Hub" },
};

export const LocationComparisonPanel: React.FC<LocationComparisonPanelProps> = ({
  locations,
  keywords,
  pairInsights,
  selectedLocationId,
  onSelectLocationFilter,
  loading,
}) => {
  const [focusedLocationId, setFocusedLocationId] = useState<number | null>(null);

  useEffect(() => {
    if (selectedLocationId) {
      setFocusedLocationId(Number(selectedLocationId));
      return;
    }
    if (locations.length > 0 && focusedLocationId === null) {
      const firstLoc =
        locations.find((l) => l.metric_record_count > 0) || locations[0];
      if (firstLoc) setFocusedLocationId(firstLoc.location_id);
    }
  }, [selectedLocationId, locations, focusedLocationId]);

  if (loading) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500 shadow-sm">
        Loading monitored Chennai locations...
      </section>
    );
  }

  const activeLocation =
    locations.find((l) => l.location_id === focusedLocationId) || locations[0] || null;

  const anyLiveMetrics = locations.some((l) => l.metric_record_count > 0);

  const pairKeywordsByLoc = new Map<number, string[]>();
  for (const p of pairInsights) {
    if (p.locationId === null) continue;
    const arr = pairKeywordsByLoc.get(p.locationId) || [];
    if (!arr.includes(p.keyword)) arr.push(p.keyword);
    pairKeywordsByLoc.set(p.locationId, arr);
  }

  const configuredKeywordsByLoc = new Map<number, string[]>();
  for (const kw of keywords) {
    if (kw.location_id) {
      const arr = configuredKeywordsByLoc.get(kw.location_id) || [];
      arr.push(kw.keyword);
      configuredKeywordsByLoc.set(kw.location_id, arr);
    }
  }

  const getMapNodeColors = (loc: SearchLocationSummaryRead) => {
    if (loc.metric_record_count === 0) {
      return {
        dot: "bg-slate-300 border-slate-400",
        chip: "border-slate-200 bg-slate-50 text-slate-600",
      };
    }
    if (loc.trend_direction === "rising") {
      return {
        dot: "bg-emerald-500 border-emerald-700",
        chip: "border-emerald-200 bg-emerald-50 text-emerald-800",
      };
    }
    if (loc.trend_direction === "stable") {
      return {
        dot: "bg-sky-500 border-sky-700",
        chip: "border-sky-200 bg-sky-50 text-sky-800",
      };
    }
    if (loc.trend_direction === "declining") {
      return {
        dot: "bg-rose-500 border-rose-700",
        chip: "border-rose-200 bg-rose-50 text-rose-800",
      };
    }
    return {
      dot: "bg-amber-400 border-amber-600",
      chip: "border-amber-200 bg-amber-50 text-amber-800",
    };
  };

  const handleLocationClick = (locId: number) => {
    setFocusedLocationId(locId);
    onSelectLocationFilter(
      selectedLocationId === String(locId) ? "" : String(locId)
    );
  };

  const activeAssignedKeywords = activeLocation
    ? configuredKeywordsByLoc.get(activeLocation.location_id) || []
    : [];
  const activeCollectedKeywords = activeLocation
    ? activeLocation.top_keywords.length > 0
      ? activeLocation.top_keywords
      : pairKeywordsByLoc.get(activeLocation.location_id) || []
    : [];
  const displayKeywords =
    activeCollectedKeywords.length > 0 ? activeCollectedKeywords : activeAssignedKeywords;

  const activePeriodLabel =
    activeLocation && activeLocation.distinct_periods.length >= 2
      ? `${formatPeriodLabel(activeLocation.distinct_periods[0])} – ${formatPeriodLabel(
          activeLocation.distinct_periods[activeLocation.distinct_periods.length - 1]
        )}`
      : activeLocation && activeLocation.distinct_periods.length === 1
      ? formatPeriodLabel(activeLocation.distinct_periods[0])
      : "Awaiting live search data.";

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3.5">
        <div className="flex items-start gap-2.5">
          <Compass className="mt-0.5 h-4 w-4 shrink-0 text-teal-600" />
          <div>
            <h2 className="text-sm font-bold text-slate-900">
              Chennai Corridor Intelligence — Schematic Diagram ({locations.length} Corridors)
            </h2>
            <p className="text-xs text-slate-500">
              Schematic layout (not to geographic scale).{" "}
              {anyLiveMetrics
                ? "Click any corridor node to inspect collected live search data and geo scope."
                : "All 12 growth corridors are configured and awaiting live search data collection."}
            </p>
          </div>
        </div>
        {selectedLocationId && (
          <button
            type="button"
            onClick={() => onSelectLocationFilter("")}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            Clear Location Filter
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Interactive 12-Location Chennai Map */}
        <div className="lg:col-span-7">
          <div className="relative h-72 w-full overflow-hidden rounded-xl border border-slate-200 bg-gradient-to-br from-slate-50 via-white to-sky-50/40">
            <svg
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="pointer-events-none absolute inset-0 h-full w-full opacity-60"
            >
              <path
                d="M 88 0 L 100 0 L 100 100 L 76 100 Q 86 65 88 0 Z"
                fill="#e0f2fe"
                opacity="0.55"
              />
              <line x1="72" y1="22" x2="10" y2="36" stroke="#cbd5e1" strokeWidth="1" strokeDasharray="2 2" />
              <line x1="68" y1="30" x2="38" y2="92" stroke="#cbd5e1" strokeWidth="1" strokeDasharray="2 2" />
              <line x1="74" y1="26" x2="88" y2="66" stroke="#cbd5e1" strokeWidth="1" strokeDasharray="2 2" />
              <circle cx="74" cy="24" r="3" fill="#94a3b8" opacity="0.5" />
              <text x="74" y="18" fontSize="3.2" textAnchor="middle" fill="#64748b" fontWeight="600">
                Chennai City Core
              </text>
            </svg>

            {locations.map((loc) => {
              const pos = CORRIDOR_MAP_COORDS[loc.location_name] || {
                x: 50,
                y: 50,
                zone: "Chennai",
              };
              const style = getMapNodeColors(loc);
              const isFocused = activeLocation?.location_id === loc.location_id;

              return (
                <button
                  key={loc.location_id}
                  type="button"
                  onClick={() => handleLocationClick(loc.location_id)}
                  style={{ left: `${pos.x}%`, top: `${pos.y}%` }}
                  title={`${loc.location_name} (${pos.zone})`}
                  className={`absolute -translate-x-1/2 -translate-y-1/2 rounded-full border px-2 py-0.5 text-[10px] font-semibold shadow-sm transition ${
                    isFocused
                      ? "z-20 scale-110 border-brand-600 bg-brand-600 text-white ring-2 ring-brand-200"
                      : `${style.chip} z-10 hover:z-20 hover:scale-105`
                  }`}
                >
                  <span className="inline-flex items-center gap-1 whitespace-nowrap">
                    <span
                      className={`h-2 w-2 rounded-full border ${
                        isFocused ? "border-white bg-white" : style.dot
                      }`}
                    />
                    <span>{loc.location_name}</span>
                  </span>
                </button>
              );
            })}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-slate-300" /> Awaiting Live Data
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" /> Rising Live Interest
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-sky-500" /> Steady Live Interest
            </span>
          </div>
        </div>

        {/* Right: Selected Location Inspector */}
        <div className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/70 p-4 lg:col-span-5">
          {activeLocation ? (
            <div className="space-y-3.5 text-xs">
              <div className="flex items-start justify-between gap-2 border-b border-slate-200 pb-3">
                <div>
                  <div className="flex items-center gap-1.5">
                    <MapPin className="h-4 w-4 text-teal-600" />
                    <h3 className="text-base font-bold text-slate-900">
                      {activeLocation.location_name}
                    </h3>
                  </div>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    {activeLocation.district || NA_LABEL} ·{" "}
                    {activeLocation.corridor || "Chennai Corridor"}
                  </p>
                </div>
                <TrendDirectionBadge direction={activeLocation.trend_direction} />
              </div>

              {activeLocation.metric_record_count === 0 && (
                <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] font-medium text-slate-600">
                  Awaiting live search data.
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] text-slate-500">Monthly Search Volume</div>
                  <div className="mt-1 text-sm font-bold text-slate-900">
                    {activeLocation.mean_monthly_searches !== null
                      ? `${Math.round(
                          Number(activeLocation.mean_monthly_searches)
                        ).toLocaleString()} / mo`
                      : NA_LABEL}
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] text-slate-500">Search Interest</div>
                  <div className="mt-1 text-sm font-bold text-slate-900">
                    {activeLocation.mean_trend_interest !== null
                      ? `${activeLocation.mean_trend_interest} / 100`
                      : NA_LABEL}
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] text-slate-500">Historical Coverage</div>
                  <div className="mt-1 font-semibold text-slate-800">{activePeriodLabel}</div>
                  <div className="text-[10px] text-slate-500">
                    {activeLocation.metric_record_count} live record
                    {activeLocation.metric_record_count === 1 ? "" : "s"}
                  </div>
                </div>

                <div className="rounded-lg border border-slate-200 bg-white p-3">
                  <div className="text-[11px] text-slate-500">Opportunity Score</div>
                  <div className="mt-1 font-bold text-teal-700">
                    {activeLocation.opportunity_score !== null ? (
                      `${Number(activeLocation.opportunity_score).toFixed(1)} / 100`
                    ) : (
                      <span className="font-semibold text-slate-500">{INSUFFICIENT_LABEL}</span>
                    )}
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Configured Property Search Keywords
                </div>
                {displayKeywords.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {displayKeywords.map((kw) => (
                      <span
                        key={kw}
                        className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-800"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="rounded-lg border border-dashed border-slate-200 bg-white px-3 py-2 text-[11px] text-slate-500">
                    No location-specific keyword assigned; general Chennai property keywords apply.
                  </p>
                )}
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-500">No monitored locations configured.</p>
          )}
        </div>
      </div>

      {/* Quick Selector Strip for All 12 Monitored Locations */}
      <div className="mt-4 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3">
        {locations.map((loc) => {
          const isSelected = activeLocation?.location_id === loc.location_id;
          return (
            <button
              key={loc.location_id}
              type="button"
              onClick={() => handleLocationClick(loc.location_id)}
              className={`rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                isSelected
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {loc.location_name}
            </button>
          );
        })}
      </div>
    </section>
  );
};
