import React, { useMemo } from "react";
import { Award, MapPin } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";
import { CorridorSchematicMap } from "./CorridorSchematicMap";
import { LocationKeywordRanking } from "./LocationKeywordRanking";
import { formatPeriodLabel } from "./keywordAnalyticsUtils";

interface LocationIntelligenceWorkspaceProps {
  locations: SearchLocationSummaryRead[];
  selectedLocationId: number | null;
  onSelectLocation: (locationId: number) => void;
  locationData: Record<string, any> | null;
  loadingLocation: boolean;
  onSelectKeyword: (keywordId: number) => void;
}

export const LocationIntelligenceWorkspace: React.FC<
  LocationIntelligenceWorkspaceProps
> = ({
  locations,
  selectedLocationId,
  onSelectLocation,
  locationData,
  loadingLocation,
  onSelectKeyword,
}) => {
  const selectedName =
    locationData?.location_name ||
    locations.find((l) => l.location_id === selectedLocationId)?.location_name ||
    "Selected Location";

  const trendData = useMemo(
    () =>
      (locationData?.location_trend || []).map((t: any) => ({
        ...t,
        label: formatPeriodLabel(t.period),
      })),
    [locationData]
  );

  const categoryData = useMemo(
    () =>
      (locationData?.category_breakdown || []).slice(0, 8).map((c: any) => ({
        name: c.category,
        avg: Math.round(c.avg_monthly_searches),
        total: c.total_volume,
      })),
    [locationData]
  );

  return (
    <div className="space-y-4">
      {/* Main Split-Screen: Minimalist Corridor Map + Selected Location Analytics */}
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,52fr)_minmax(0,48fr)]">
        {/* Left — Restored Minimalist Schematic Corridor Map */}
        <div className="min-w-0">
          <CorridorSchematicMap
            locations={locations}
            selectedLocationId={selectedLocationId}
            onSelectLocation={onSelectLocation}
          />
        </div>

        {/* Right — Dynamic Selected Location Analytics */}
        <div className="min-w-0 space-y-3.5">
          {loadingLocation || !locationData ? (
            <div className="rounded-2xl border border-lux-border bg-white p-10 text-center text-sm text-slate-500">
              Loading search intelligence for {selectedName}...
            </div>
          ) : (
            <>
              {/* Compact Summary Cards */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-[#B69A65]/50 bg-[#B69A65]/10 p-3.5">
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-[#493629]">
                    <Award className="h-3.5 w-3.5 text-[#B69A65]" />
                    Most Searched in {selectedName}
                  </div>
                  <div className="mt-1 text-base font-bold text-[#242424]">
                    {locationData.most_searched?.keyword || "No monthly volume reported"}
                  </div>
                  {locationData.most_searched?.avg_monthly_searches != null && (
                    <div className="mt-0.5 text-xs font-semibold text-[#174B37]">
                      {Math.round(
                        locationData.most_searched.avg_monthly_searches
                      ).toLocaleString()}{" "}
                      avg monthly searches
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-lux-border bg-white p-3.5">
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                    <MapPin className="h-3.5 w-3.5 text-[#174B37]" />
                    Search Audience Scope
                  </div>
                  <div className="mt-1 text-sm font-bold text-[#242424]">
                    {locationData.search_audience}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-500">
                    {(locationData.ranked_keywords || []).length} keywords ranked ·{" "}
                    {(locationData.infrastructure_projects || []).length} infra projects
                  </div>
                </div>
              </div>

              {/* Actual PostgreSQL Keyword Rankings */}
              <LocationKeywordRanking
                title={`Top Property Keywords — ${selectedName}`}
                locationName={selectedName}
                rankedKeywords={locationData.ranked_keywords || []}
                unavailableKeywords={locationData.unavailable_keywords || []}
                categoriesAvailable={locationData.categories_available || []}
                onSelectKeyword={onSelectKeyword}
              />
            </>
          )}
        </div>
      </div>

      {/* Below: Historical Search Trends, Property Category Analysis, Infrastructure */}
      {!loadingLocation && locationData && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* 12-Month Historical Search Trend */}
          <div className="rounded-2xl border border-lux-border bg-white p-4 shadow-sm lg:col-span-6">
            <h3 className="mb-1 text-sm font-bold text-[#242424]">
              12-Month Generic Search Trend — {selectedName}
            </h3>
            <p className="mb-3 text-[11px] text-slate-500">
              Average monthly searches across valid generic property keywords
            </p>
            {trendData.length === 0 ? (
              <div className="flex h-48 items-center justify-center rounded-xl bg-lux-ivory/50 text-xs text-slate-500">
                No historical monthly series available for {selectedName}.
              </div>
            ) : (
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={trendData}>
                    <CartesianGrid stroke="#E7E2D9" strokeDasharray="3 3" />
                    <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#64748B" }} width={36} />
                    <Tooltip
                      contentStyle={{
                        borderRadius: "10px",
                        borderColor: "#E7E2D9",
                        fontSize: "12px",
                      }}
                    />
                    <Line
                      type="monotone"
                      dataKey="avg_searches"
                      name="Avg Monthly Searches"
                      stroke="#174B37"
                      strokeWidth={2.5}
                      dot={{ r: 3, fill: "#B69A65", stroke: "#174B37", strokeWidth: 1 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          {/* Property Category Demand Breakdown */}
          <div className="rounded-2xl border border-lux-border bg-white p-4 shadow-sm lg:col-span-6">
            <h3 className="mb-1 text-sm font-bold text-[#242424]">
              Property Category Demand — {selectedName}
            </h3>
            <p className="mb-3 text-[11px] text-slate-500">
              Average monthly searches per keyword category (generic keywords)
            </p>
            {categoryData.length === 0 ? (
              <div className="flex h-48 items-center justify-center rounded-xl bg-lux-ivory/50 text-xs text-slate-500">
                No category breakdown available for {selectedName}.
              </div>
            ) : (
              <div className="h-52 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={categoryData}
                    layout="vertical"
                    margin={{ left: 6, right: 16 }}
                  >
                    <CartesianGrid
                      stroke="#E7E2D9"
                      strokeDasharray="3 3"
                      horizontal={false}
                    />
                    <XAxis type="number" tick={{ fontSize: 10, fill: "#64748B" }} />
                    <YAxis
                      dataKey="name"
                      type="category"
                      width={125}
                      tick={{ fontSize: 10, fill: "#242424" }}
                    />
                    <Tooltip
                      contentStyle={{
                        borderRadius: "10px",
                        borderColor: "#E7E2D9",
                        fontSize: "12px",
                      }}
                    />
                    <Bar
                      dataKey="avg"
                      name="Avg/Keyword"
                      fill="#174B37"
                      radius={[0, 6, 6, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          {/* Verified Infrastructure Developments (Module 1 Read-Only) */}
          {(locationData.infrastructure_projects || []).length > 0 && (
            <div className="rounded-2xl border border-lux-border bg-white p-4 shadow-sm lg:col-span-12">
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <h3 className="text-sm font-bold text-[#242424]">
                  Related Infrastructure Developments — {selectedName}
                </h3>
                <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[10px] font-semibold text-sky-700">
                  From Module 1
                </span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {locationData.infrastructure_projects.map((p: any) => (
                  <div
                    key={p.id}
                    className="rounded-xl border border-lux-border bg-lux-ivory/50 px-3 py-2 text-xs"
                  >
                    <div className="font-semibold text-[#242424]">{p.project_name}</div>
                    <div className="mt-0.5 flex items-center justify-between text-[10.5px] text-slate-500">
                      <span>{p.category || "Infrastructure"}</span>
                      <span className="font-semibold text-[#174B37]">{p.status}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
