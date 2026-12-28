import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";

interface ManagementReportsViewProps {
  overview: Record<string, any> | null;
  locations: SearchLocationSummaryRead[];
  categories: string[];
}

type FormatKey = "xlsx" | "pdf" | "csv";

function formatLongPeriodRange(periods?: string[]): string {
  if (!periods || periods.length === 0) return "Historical Monthly Window";
  const valid = periods
    .filter((p) => p && p !== "rolling_12m" && p.includes("-"))
    .sort();
  if (valid.length === 0) return "Historical Monthly Window";
  const names = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
  ];
  const label = (p: string) => {
    const [y, m] = p.split("-");
    const idx = Number(m) - 1;
    return names[idx] ? `${names[idx]} ${y}` : p;
  };
  return `${label(valid[0])} to ${label(valid[valid.length - 1])}`;
}

export const ManagementReportsView: React.FC<ManagementReportsViewProps> = ({
  overview,
  locations,
  categories,
}) => {
  const [downloading, setDownloading] = useState<FormatKey | null>(null);
  const [statusMap, setStatusMap] = useState<
    Partial<Record<FormatKey, { ok: boolean; msg: string }>>
  >({});
  const [showDetails, setShowDetails] = useState(false);

  const [filterLocation, setFilterLocation] = useState("");
  const [filterCategory, setFilterCategory] = useState("");

  const totalActive = overview?.active_keywords ?? 0;
  const unavailableCount = overview?.data_quality?.unavailable_keywords ?? 0;
  const collectedCount = Math.max(0, totalActive - unavailableCount);
  const coveragePct =
    totalActive > 0 ? ((collectedCount / totalActive) * 100).toFixed(1) : "0.0";

  const reportingPeriod = useMemo(() => {
    const trendPeriods = (overview?.monthly_trends || []).map(
      (t: any) => t.period as string
    );
    return formatLongPeriodRange(trendPeriods);
  }, [overview]);

  const today = new Date().toISOString().slice(0, 10);

  const handleDownload = async (format: FormatKey) => {
    const meta: Record<
      FormatKey,
      { endpoint: "/export/report.xlsx" | "/export/report.pdf" | "/export/metrics.csv"; fallback: string }
    > = {
      xlsx: {
        endpoint: "/export/report.xlsx",
        fallback: `StepsStone_Search_Intelligence_${today}.xlsx`,
      },
      pdf: {
        endpoint: "/export/report.pdf",
        fallback: `StepsStone_Executive_Report_${today}.pdf`,
      },
      csv: {
        endpoint: "/export/metrics.csv",
        fallback: `StepsStone_Keyword_Data_${today}.csv`,
      },
    };

    setDownloading(format);
    setStatusMap((prev) => ({ ...prev, [format]: undefined }));
    try {
      const { filename, sizeBytes } =
        await searchIntelligenceClient.downloadExportFile(
          meta[format].endpoint,
          meta[format].fallback
        );
      setStatusMap((prev) => ({
        ...prev,
        [format]: {
          ok: true,
          msg: `Downloaded ${filename} (${(sizeBytes / 1024).toFixed(1)} KB)`,
        },
      }));
    } catch (err) {
      setStatusMap((prev) => ({
        ...prev,
        [format]: {
          ok: false,
          msg:
            err instanceof Error
              ? err.message
              : "Unable to generate report. Please retry.",
        },
      }));
    } finally {
      setDownloading(null);
    }
  };

  const cards: Array<{
    key: FormatKey;
    title: string;
    subtitle: string;
    icon: React.ReactNode;
    accent: string;
    buttonLabel: string;
  }> = [
    {
      key: "xlsx",
      title: "Complete Excel Report (.xlsx)",
      subtitle:
        "11 structured worksheets: Executive Summary with native chart, Location Intelligence, Customer Search Demand, Property Categories, Monthly Trends, Rising/Declining, Competitors, Brand Analysis, Opportunities, Data Quality & Methodology.",
      icon: <FileSpreadsheet className="h-6 w-6 text-[#174B37]" />,
      accent: "border-[#174B37]/25 hover:border-[#174B37]",
      buttonLabel: "Download Excel Workbook",
    },
    {
      key: "pdf",
      title: "Executive Management Report (.pdf)",
      subtitle:
        "Branded, concise boardroom-ready PDF covering executive summary, KPIs, location insights, category demand, competitor benchmarks, and data limitations.",
      icon: <FileText className="h-6 w-6 text-[#B69A65]" />,
      accent: "border-[#B69A65]/40 hover:border-[#B69A65]",
      buttonLabel: "Download Executive PDF",
    },
    {
      key: "csv",
      title: "Raw Search Data (.csv)",
      subtitle:
        "UTF-8 with BOM CSV export compatible with Excel and WPS Office, including keyword metadata, search audience, reporting periods, metrics, and formula-injection protection.",
      icon: <Download className="h-6 w-6 text-slate-600" />,
      accent: "border-slate-200 hover:border-slate-400",
      buttonLabel: "Download Raw CSV",
    },
  ];

  return (
    <div className="space-y-4">
      {/* Dynamic PostgreSQL KPI Summary Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-2xl border border-lux-border bg-white p-3.5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            Total Tracked Keywords
          </div>
          <div className="mt-1 text-xl font-bold text-[#242424] tabular-nums">
            {totalActive}
          </div>
          <div className="text-[10.5px] text-slate-500">
            {collectedCount} collected · {unavailableCount} unavailable
          </div>
        </div>

        <div className="rounded-2xl border border-lux-border bg-white p-3.5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            Historical Coverage
          </div>
          <div className="mt-1 text-xl font-bold text-[#174B37] tabular-nums">
            {coveragePct}%
          </div>
          <div className="text-[10.5px] text-slate-500">
            {overview?.total_metric_records?.toLocaleString() ?? 0} total DB records
          </div>
        </div>

        <div className="rounded-2xl border border-lux-border bg-white p-3.5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            Monitored Locations
          </div>
          <div className="mt-1 text-xl font-bold text-[#242424] tabular-nums">
            {locations.length}
          </div>
          <div className="text-[10.5px] text-slate-500">Chennai corridors tracked</div>
        </div>

        <div className="rounded-2xl border border-lux-border bg-white p-3.5 shadow-sm">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            Reporting Period
          </div>
          <div className="mt-1 text-sm font-bold text-[#174B37]">
            {reportingPeriod}
          </div>
          <div className="text-[10px] text-slate-500">
            Google Ads v26 (Historical Monthly)
          </div>
        </div>
      </div>

      {/* Scope Reference Filters */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-lux-border bg-white px-4 py-3 text-xs shadow-sm">
        <span className="font-semibold text-slate-600">Report Scope Preview:</span>
        <select
          value={filterLocation}
          onChange={(e) => setFilterLocation(e.target.value)}
          aria-label="Filter report preview by location"
          className="h-8 rounded-lg border border-lux-border bg-lux-ivory/50 px-2.5 text-xs focus:border-[#B69A65] focus:bg-white focus:outline-none"
        >
          <option value="">All 12 Monitored Locations</option>
          {locations.map((l) => (
            <option key={l.location_id} value={String(l.location_id)}>
              {l.location_name}
            </option>
          ))}
        </select>
        <select
          value={filterCategory}
          onChange={(e) => setFilterCategory(e.target.value)}
          aria-label="Filter report preview by category"
          className="h-8 rounded-lg border border-lux-border bg-lux-ivory/50 px-2.5 text-xs focus:border-[#B69A65] focus:bg-white focus:outline-none"
        >
          <option value="">All Property Categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <span className="ml-auto text-[10.5px] text-slate-400">
          Downloads include the full validated PostgreSQL dataset for management audit
        </span>
      </div>

      {/* 3 Professional Download Cards */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {cards.map((card) => {
          const isBusy = downloading === card.key;
          const st = statusMap[card.key];
          return (
            <div
              key={card.key}
              className={`flex flex-col justify-between rounded-2xl border bg-white p-5 shadow-sm transition ${card.accent}`}
            >
              <div>
                <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-lux-ivory">
                  {card.icon}
                </div>
                <h3 className="font-serif text-base font-bold text-[#242424]">
                  {card.title}
                </h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-500">
                  {card.subtitle}
                </p>
              </div>

              <div className="mt-5 space-y-2">
                <button
                  type="button"
                  disabled={downloading !== null}
                  onClick={() => handleDownload(card.key)}
                  className={`inline-flex h-9 w-full items-center justify-center gap-2 rounded-xl px-4 text-xs font-bold transition disabled:opacity-55 ${
                    card.key === "xlsx"
                      ? "bg-[#174B37] text-white hover:bg-[#174B37]/90"
                      : card.key === "pdf"
                      ? "bg-[#B69A65] text-white hover:bg-[#B69A65]/90"
                      : "border border-lux-border bg-white text-[#174B37] hover:bg-lux-ivory"
                  }`}
                >
                  {isBusy ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Generating...
                    </>
                  ) : (
                    <>
                      <Download className="h-3.5 w-3.5" />
                      {card.buttonLabel}
                    </>
                  )}
                </button>

                {st && (
                  <div
                    className={`flex items-start gap-1.5 rounded-lg px-2.5 py-2 text-[11px] ${
                      st.ok
                        ? "bg-emerald-50 text-emerald-800"
                        : "bg-rose-50 text-rose-800"
                    }`}
                  >
                    {st.ok ? (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    ) : (
                      <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <span className="break-words">{st.msg}</span>
                      {!st.ok && (
                        <button
                          type="button"
                          onClick={() => handleDownload(card.key)}
                          className="ml-2 inline-flex items-center gap-1 font-bold underline"
                        >
                          <RefreshCw className="h-2.5 w-2.5" /> Retry
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Collapsible Administrator Data Quality & Methodology */}
      <div className="rounded-2xl border border-lux-border bg-white shadow-sm">
        <button
          type="button"
          onClick={() => setShowDetails((v) => !v)}
          className="flex w-full items-center justify-between px-5 py-3.5 text-left text-xs font-semibold text-slate-600 hover:text-[#174B37]"
        >
          <span className="inline-flex items-center gap-2">
            <Briefcase className="h-3.5 w-3.5 text-[#B69A65]" />
            Data Quality &amp; Methodology Reference
          </span>
          {showDetails ? (
            <ChevronUp className="h-4 w-4" />
          ) : (
            <ChevronDown className="h-4 w-4" />
          )}
        </button>
        {showDetails && (
          <div className="border-t border-lux-border px-5 py-4 text-xs text-slate-600">
            <p className="leading-relaxed">
              Reports reflect <strong>historical monthly search volumes</strong> retrieved
              from Google Ads REST API v26 (read-only). Unavailable volumes are preserved
              as blank/NULL and never converted to zero. Chennai City and Tamil Nadu State
              audiences are kept separate, and tracked brand share represents observed
              branded search volume — not overall real estate market share or sales.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
