import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { InfrastructureIntelligenceOverviewResponse } from "../types/intelligence";

interface InfrastructureAnalyticsChartsProps {
  data: InfrastructureIntelligenceOverviewResponse;
  onFilterCategory: (category: string) => void;
  onFilterStatus: (status: string) => void;
  onFilterVerification: (verificationStatus: string) => void;
  onSelectLocation: (locationName: string) => void;
}

const STATUS_DISPLAY: Record<string, { label: string; color: string }> = {
  ongoing: { label: "Ongoing", color: "#174C36" },
  proposed: { label: "Proposed", color: "#64748B" },
  new: { label: "Newly Announced", color: "#0284C7" },
  awaiting_approval: { label: "Awaiting Approval", color: "#E88B32" },
  completed: { label: "Completed", color: "#2E7D5B" },
};

const VERIFICATION_COLORS: Record<string, { code: string; color: string }> = {
  Verified: { code: "verified", color: "#174C36" },
  "Partially Verified": { code: "partially_verified", color: "#E88B32" },
  Unverified: { code: "unverified", color: "#DC2626" },
};

interface TooltipPayloadEntry {
  name?: string;
  value?: number;
  color?: string;
  payload?: Record<string, unknown>;
}

const ChartTooltip: React.FC<{
  active?: boolean;
  payload?: TooltipPayloadEntry[];
  label?: string;
  unit?: string;
}> = ({ active, payload, label, unit = "projects" }) => {
  if (!active || !payload || payload.length === 0) return null;
  const title = label || String(payload[0]?.name || "");
  return (
    <div className="rounded-xl border border-slate-700/80 bg-[#172B3A] px-3 py-2 text-xs text-white shadow-lg">
      {title && <div className="mb-1 font-semibold text-slate-100">{title}</div>}
      <div className="space-y-0.5">
        {payload.map((entry, idx) => (
          <div key={idx} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-slate-200">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: entry.color || "#E88B32" }}
              />
              <span>{entry.name || "Count"}</span>
            </span>
            <span className="font-bold tabular-nums text-white">
              {entry.value ?? 0} {unit}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

export const InfrastructureAnalyticsCharts: React.FC<InfrastructureAnalyticsChartsProps> = ({
  data,
  onFilterCategory,
  onFilterStatus,
  onFilterVerification,
  onSelectLocation,
}) => {
  const charts = data.charts || {};

  const categoryData = (charts.category_distribution || []).map((c) => ({
    name: c.label,
    projects: c.value,
  }));
  const categoryTotal = categoryData.reduce((acc, c) => acc + c.projects, 0);

  const statusData = (charts.status_distribution || []).map((s) => ({
    rawStatus: s.label,
    name: STATUS_DISPLAY[s.label]?.label || s.label,
    value: s.value,
    color: STATUS_DISPLAY[s.label]?.color || "#64748B",
  }));
  const statusTotal = statusData.reduce((acc, s) => acc + s.value, 0);

  const corridorData = (charts.location_coverage || []).map((l) => ({
    name: l.label,
    Direct: l.direct,
    Corridor: l.corridor,
    total: l.total,
  }));

  const verificationData = (charts.verification_distribution || []).map((v) => ({
    name: v.label,
    code: VERIFICATION_COLORS[v.label]?.code || "",
    projects: v.value,
    color: VERIFICATION_COLORS[v.label]?.color || "#64748B",
  }));

  return (
    <section aria-label="Infrastructure analytics charts" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="font-display text-base font-bold text-ss-ink">
            Portfolio Analytics &amp; Coverage
          </h2>
          <p className="text-xs text-ss-muted">
            Interactive distributions reconciled directly against PostgreSQL records (units:
            projects). Click any bar or status slice to filter the table below.
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 1. Infrastructure Category Distribution */}
        <div className="rounded-2xl border border-ss-border bg-white p-5 shadow-[0_1px_2px_rgba(23,43,58,0.04)]">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-ss-ink">
                Infrastructure Category Distribution
              </h3>
              <p className="text-[11px] text-ss-muted">
                Total reconciled: {categoryTotal} projects · Click a bar to filter
              </p>
            </div>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={categoryData}
                layout="vertical"
                margin={{ top: 4, right: 20, left: 10, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8EE" horizontal={false} />
                <XAxis
                  type="number"
                  allowDecimals={false}
                  tick={{ fontSize: 11, fill: "#526575" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                />
                <YAxis
                  dataKey="name"
                  type="category"
                  width={158}
                  tick={{ fontSize: 11, fill: "#172B3A" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "#F1F5F9" }} />
                <Bar
                  dataKey="projects"
                  name="Projects"
                  fill="#174C36"
                  radius={[0, 6, 6, 0]}
                  barSize={16}
                  className="cursor-pointer"
                  onClick={(_entry, index) => {
                    const item = categoryData[index];
                    if (item?.name) onFilterCategory(item.name);
                  }}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 2. Project Status Distribution (All 5 Statuses) */}
        <div className="rounded-2xl border border-ss-border bg-white p-5 shadow-[0_1px_2px_rgba(23,43,58,0.04)]">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-ss-ink">Project Status Distribution</h3>
              <p className="text-[11px] text-ss-muted">
                All {statusTotal} tracked projects including Proposed ({statusData.find((s) => s.rawStatus === "proposed")?.value ?? 0})
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 items-center gap-3 sm:grid-cols-12">
            <div className="h-56 sm:col-span-6">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={statusData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={52}
                    outerRadius={82}
                    paddingAngle={2}
                    className="cursor-pointer"
                    onClick={(_entry, index) => {
                      const item = statusData[index];
                      if (item?.rawStatus) onFilterStatus(item.rawStatus);
                    }}
                  >
                    {statusData.map((entry) => (
                      <Cell key={entry.rawStatus} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip content={<ChartTooltip />} />
                </PieChart>
              </ResponsiveContainer>
            </div>

            <div className="space-y-2 sm:col-span-6">
              {statusData.map((item) => (
                <button
                  key={item.rawStatus}
                  type="button"
                  onClick={() => onFilterStatus(item.rawStatus)}
                  className="flex w-full items-center justify-between rounded-xl border border-ss-border bg-[#F8FAFB] px-3 py-2 text-xs transition hover:border-ss-primary/50 hover:bg-white"
                >
                  <span className="flex items-center gap-2 font-medium text-ss-ink">
                    <span
                      className="h-2.5 w-2.5 rounded-full"
                      style={{ backgroundColor: item.color }}
                    />
                    <span>{item.name}</span>
                  </span>
                  <span className="font-bold tabular-nums text-ss-ink">
                    {item.value}{" "}
                    <span className="font-normal text-ss-muted">
                      ({statusTotal > 0 ? Math.round((item.value / statusTotal) * 100) : 0}%)
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* 3. 12-Corridor Direct Scope vs. Corridor Association */}
        <div className="rounded-2xl border border-ss-border bg-white p-5 shadow-[0_1px_2px_rgba(23,43,58,0.04)]">
          <div className="mb-3">
            <h3 className="text-sm font-bold text-ss-ink">
              12-Corridor: Direct Scope vs. Corridor Association
            </h3>
            <p className="text-[11px] text-ss-muted">
              Projects intersecting each monitored corridor · Click any bar to inspect corridor
              impact
            </p>
          </div>

          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={corridorData}
                layout="vertical"
                margin={{ top: 4, right: 20, left: 10, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8EE" horizontal={false} />
                <XAxis
                  type="number"
                  allowDecimals={false}
                  tick={{ fontSize: 11, fill: "#526575" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                />
                <YAxis
                  dataKey="name"
                  type="category"
                  width={122}
                  tick={{ fontSize: 11, fill: "#172B3A" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "#F1F5F9" }} />
                <Legend
                  wrapperStyle={{ fontSize: "11px", paddingTop: "6px" }}
                  iconType="circle"
                />
                <Bar
                  dataKey="Direct"
                  name="Direct Scope"
                  stackId="a"
                  fill="#174C36"
                  barSize={14}
                  className="cursor-pointer"
                  onClick={(_entry, index) => {
                    const item = corridorData[index];
                    if (item?.name) onSelectLocation(item.name);
                  }}
                />
                <Bar
                  dataKey="Corridor"
                  name="Corridor Assoc."
                  stackId="a"
                  fill="#E88B32"
                  radius={[0, 5, 5, 0]}
                  barSize={14}
                  className="cursor-pointer"
                  onClick={(_entry, index) => {
                    const item = corridorData[index];
                    if (item?.name) onSelectLocation(item.name);
                  }}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 4. Verification Confidence */}
        <div className="rounded-2xl border border-ss-border bg-white p-5 shadow-[0_1px_2px_rgba(23,43,58,0.04)]">
          <div className="mb-3">
            <h3 className="text-sm font-bold text-ss-ink">Verification Confidence</h3>
            <p className="text-[11px] text-ss-muted">
              Stored verification tier (kept distinct from primary official document count) · Click
              to filter
            </p>
          </div>

          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={verificationData}
                margin={{ top: 10, right: 16, left: 0, bottom: 4 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8EE" vertical={false} />
                <XAxis
                  dataKey="name"
                  tick={{ fontSize: 11, fill: "#172B3A" }}
                  axisLine={{ stroke: "#CBD5E1" }}
                />
                <YAxis
                  allowDecimals={false}
                  tick={{ fontSize: 11, fill: "#526575" }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<ChartTooltip />} cursor={{ fill: "#F1F5F9" }} />
                <Bar
                  dataKey="projects"
                  name="Projects"
                  radius={[6, 6, 0, 0]}
                  barSize={44}
                  className="cursor-pointer"
                  onClick={(_entry, index) => {
                    const item = verificationData[index];
                    if (item?.code) onFilterVerification(item.code);
                  }}
                >
                  {verificationData.map((v) => (
                    <Cell key={v.name} fill={v.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-2 flex flex-wrap justify-center gap-4 text-[11px] text-ss-muted">
            {verificationData.map((v) => (
              <span key={v.name} className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: v.color }} />
                <span>
                  {v.name}: <strong className="text-ss-ink">{v.projects}</strong>
                </span>
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
};
