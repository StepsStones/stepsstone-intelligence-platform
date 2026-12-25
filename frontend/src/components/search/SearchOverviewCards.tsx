import React from "react";
import { Database, KeyRound, MapPin, WifiOff, Wifi } from "lucide-react";
import type {
  GoogleAdsStatusResponse,
  SearchLocationSummaryRead,
  SearchSummaryResponse,
} from "../../types/searchIntelligence";
import {
  type DatasetProvenanceSummary,
  INSUFFICIENT_LABEL,
  NA_LABEL,
  NOT_CONNECTED_LABEL,
  formatSourceTypeLabel,
} from "./keywordAnalyticsUtils";

export const TrendDirectionBadge: React.FC<{ direction: string | null }> = ({ direction }) => {
  const dir = direction || "insufficient_data";
  const styleMap: Record<string, { label: string; classes: string }> = {
    rising: { label: "Rising", classes: "bg-emerald-50 text-emerald-700 border-emerald-200" },
    stable: { label: "Steady", classes: "bg-sky-50 text-sky-700 border-sky-200" },
    declining: { label: "Slowing", classes: "bg-rose-50 text-rose-700 border-rose-200" },
    insufficient_data: {
      label: INSUFFICIENT_LABEL,
      classes: "bg-slate-100 text-slate-600 border-slate-200",
    },
  };
  const cfg = styleMap[dir] || styleMap.insufficient_data;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${cfg.classes}`}
    >
      {cfg.label}
    </span>
  );
};

export const SourceTypeBadge: React.FC<{ sourceType: string | null }> = ({ sourceType }) => {
  if (!sourceType) {
    return (
      <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
        {NOT_CONNECTED_LABEL}
      </span>
    );
  }
  const map: Record<string, { label: string; classes: string }> = {
    google_ads_api: {
      label: "Google Ads (Live)",
      classes: "bg-brand-50 text-brand-700 border-brand-200",
    },
    google_trends_official_alpha: {
      label: "Google Trends",
      classes: "bg-indigo-50 text-indigo-700 border-indigo-200",
    },
    google_trends_unofficial: {
      label: "Google Trends",
      classes: "bg-amber-50 text-amber-800 border-amber-200",
    },
  };
  const cfg = map[sourceType] || {
    label: formatSourceTypeLabel(sourceType),
    classes: "bg-slate-100 text-slate-700 border-slate-200",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${cfg.classes}`}
    >
      {cfg.label}
    </span>
  );
};

interface SearchOverviewCardsProps {
  summary: SearchSummaryResponse | null;
  locations: SearchLocationSummaryRead[];
  provenance: DatasetProvenanceSummary;
  googleAdsStatus?: GoogleAdsStatusResponse | null;
  loading: boolean;
}

export const SearchOverviewCards: React.FC<SearchOverviewCardsProps> = ({
  summary,
  locations,
  provenance,
  googleAdsStatus,
  loading,
}) => {
  const totalMetrics = summary?.total_metrics_collected ?? 0;
  const isLiveConnected =
    Boolean(googleAdsStatus?.configured) ||
    provenance.hasAnyLiveMetrics ||
    Boolean(summary?.latest_research_run);

  const cards = [
    {
      label: "Configured Property Keywords",
      value: loading ? "..." : summary ? String(summary.active_keywords) : NA_LABEL,
      sub: summary
        ? `${summary.total_keywords} active search terms configured`
        : "Keyword configuration unavailable",
      icon: KeyRound,
      accent: "border-brand-100 bg-brand-50 text-brand-600",
      valueClass: "text-3xl font-bold text-slate-900",
    },
    {
      label: "Monitored Chennai Locations",
      value: loading
        ? "..."
        : summary
        ? String(summary.monitored_locations_count)
        : String(locations.length || NA_LABEL),
      sub: "Greater Chennai priority growth corridors",
      icon: MapPin,
      accent: "border-teal-100 bg-teal-50 text-teal-600",
      valueClass: "text-3xl font-bold text-slate-900",
    },
    {
      label: "Live Data Collection",
      value: loading ? "..." : isLiveConnected ? "Connected" : NOT_CONNECTED_LABEL,
      sub: isLiveConnected
        ? googleAdsStatus?.configured
          ? `Google Ads REST API ${googleAdsStatus.api_version} active (read-only)`
          : "Verified search provider active"
        : "Google Ads & Google Trends credentials not connected",
      icon: isLiveConnected ? Wifi : WifiOff,
      accent: isLiveConnected
        ? "border-emerald-100 bg-emerald-50 text-emerald-600"
        : "border-slate-200 bg-slate-100 text-slate-500",
      valueClass: isLiveConnected
        ? "text-xl font-bold text-emerald-700"
        : "text-xl font-bold text-slate-700",
    },
    {
      label: "Available Live Search Records",
      value: loading ? "..." : summary ? String(totalMetrics) : NA_LABEL,
      sub:
        totalMetrics > 0
          ? `${provenance.distinctPeriods.length} monthly period(s) collected`
          : "No live search records collected yet",
      icon: Database,
      accent: "border-slate-200 bg-slate-50 text-slate-600",
      valueClass: "text-3xl font-bold text-slate-900",
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                {card.label}
              </p>
              <p className={`mt-2 tracking-tight ${card.valueClass}`}>{card.value}</p>
              <p className="mt-1 text-xs text-slate-500">{card.sub}</p>
            </div>
            <div className={`shrink-0 rounded-xl border p-2.5 ${card.accent}`}>
              <Icon className="h-4 w-4" />
            </div>
          </div>
        );
      })}
    </div>
  );
};
