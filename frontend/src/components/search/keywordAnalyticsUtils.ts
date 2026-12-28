import type {
  GlobalSearchAnalysisFilters,
  KeywordMetricRead,
  KeywordRead,
} from "../../types/searchIntelligence";

export const NA_LABEL = "Not Available";
export const INSUFFICIENT_LABEL = "Insufficient Data";
export const NOT_CONNECTED_LABEL = "Not Connected";

export const BUSINESS_PROPERTY_CATEGORIES = [
  "Residential Plots",
  "Approved Plots",
  "Residential Land",
  "Property Investment",
  "Apartments & Flats",
  "Villas",
  "Residential Property",
  "Gated Communities",
  "Developers & Promoters",
  "Commercial Properties",
  "Senior Living",
] as const;

export type BusinessPropertyCategory = (typeof BUSINESS_PROPERTY_CATEGORIES)[number];

const SUPPORTED_CATEGORY_SET = new Set<string>(BUSINESS_PROPERTY_CATEGORIES);

/**
 * Return the database property category directly when it matches one of the
 * configured business categories, or map legacy text cleanly as fallback.
 */
export function getPropertyCategory(
  keyword: string,
  backendCategory?: string | null
): BusinessPropertyCategory {
  if (backendCategory && SUPPORTED_CATEGORY_SET.has(backendCategory)) {
    return backendCategory as BusinessPropertyCategory;
  }

  const text = `${keyword || ""}`.toLowerCase();

  if (/\b(senior\s*living|retirement\s*home|elder)\b/i.test(text)) {
    return "Senior Living";
  }
  if (/\b(developer|promoter|real\s*estate\s*compan)\b/i.test(text)) {
    return "Developers & Promoters";
  }
  if (/\b(gated\s*communit|gated\s*layout|township)\b/i.test(text)) {
    return "Gated Communities";
  }
  if (/\b(independent\s*house|row\s*house)\b/i.test(text)) {
    return "Residential Property";
  }
  if (/\b(villa|villas|bungalow)\b/i.test(text)) {
    return "Villas";
  }
  if (/\b(apartment|apartments|flat|flats|\d+\s*bhk)\b/i.test(text)) {
    return "Apartments & Flats";
  }
  if (/\b(commercial|office\s*space|retail|warehouse|industrial\s*plot)\b/i.test(text)) {
    return "Commercial Properties";
  }
  if (/\b(dtcp|cmda|rera|approved)\b/i.test(text)) {
    return "Approved Plots";
  }
  if (/\b(invest|investment|roi|appreciation|return|best\s*places\s*to\s*buy)\b/i.test(text)) {
    return "Property Investment";
  }
  if (/\b(land|acre|ground)\b/i.test(text) && !/\bplot\b/i.test(text)) {
    return "Residential Land";
  }
  return "Residential Plots";
}

export function getKeywordWordCount(keyword: string): number {
  const tokens = keyword.trim().split(/\s+/).filter(Boolean);
  return tokens.length;
}

export function classifyKeywordTail(keyword: string): "short_tail" | "long_tail" {
  return getKeywordWordCount(keyword) <= 3 ? "short_tail" : "long_tail";
}

export function formatSourceTypeLabel(sourceType: string): string {
  const labels: Record<string, string> = {
    google_ads_api: "Google Ads (Live)",
    google_trends_official_alpha: "Google Trends Official (0–100)",
    google_trends_unofficial: "Google Trends (0–100)",
  };
  return labels[sourceType] || sourceType;
}

export function formatCompetitionLabel(level?: string | null): string {
  if (!level) return NA_LABEL;
  const normalized = level.trim().toUpperCase();
  if (normalized === "LOW") return "Low Ad Competition";
  if (normalized === "MEDIUM") return "Moderate Ad Competition";
  if (normalized === "HIGH") return "High Ad Competition";
  return level;
}

export function formatPeriodLabel(period: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(period);
  if (!match) return period;
  const year = Number(match[1]);
  const monthIdx = Number(match[2]) - 1;
  const date = new Date(year, monthIdx, 1);
  if (Number.isNaN(date.getTime())) return period;
  return date.toLocaleDateString("en-IN", { month: "short", year: "numeric" });
}

export function formatTimestamp(value?: string | null): string {
  if (!value) return NA_LABEL;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return NA_LABEL;
  return date.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export interface DatasetProvenanceSummary {
  hasLiveGoogleAds: boolean;
  hasLiveTrends: boolean;
  hasAnyLiveMetrics: boolean;
  distinctPeriods: string[];
  latestCollectedAt: string | null;
}

export function analyzeDatasetProvenance(
  metrics: KeywordMetricRead[],
  sourceBreakdown?: Record<string, number>
): DatasetProvenanceSummary {
  const sourceKeys = new Set<string>([
    ...Object.keys(sourceBreakdown || {}),
    ...metrics.map((m) => m.source_type),
  ]);

  const hasLiveGoogleAds = sourceKeys.has("google_ads_api");
  const hasLiveTrends =
    sourceKeys.has("google_trends_official_alpha") || sourceKeys.has("google_trends_unofficial");
  const distinctPeriods = Array.from(new Set(metrics.map((m) => m.search_period))).sort();

  let latestCollectedAt: string | null = null;
  let latestMs = -1;
  for (const m of metrics) {
    if (m.collected_at) {
      const ms = new Date(m.collected_at).getTime();
      if (!Number.isNaN(ms) && ms > latestMs) {
        latestMs = ms;
        latestCollectedAt = m.collected_at;
      }
    }
  }

  return {
    hasLiveGoogleAds,
    hasLiveTrends,
    hasAnyLiveMetrics: metrics.length > 0 && (hasLiveGoogleAds || hasLiveTrends),
    distinctPeriods,
    latestCollectedAt,
  };
}

export interface KeywordLocationPairInsight {
  key: string;
  keywordId: number;
  keyword: string;
  backendCategory: string;
  propertyCategory: BusinessPropertyCategory;
  locationId: number | null;
  locationName: string;
  periodCount: number;
  earliestPeriod: string;
  latestPeriod: string;
  latestVolume: number | null;
  earliestVolume: number | null;
  volumeChangePct: number | null;
  latestTrendInterest: number | null;
  earliestTrendInterest: number | null;
  trendPointDelta: number | null;
  latestCompetitionLevel: string | null;
  latestCompetitionIndex: number | null;
  sourceTypes: string[];
  lastCollectedAt: string | null;
  trendDirection: "rising" | "stable" | "declining" | "insufficient_data";
  opportunitySignal: string;
  opportunityTone: "emerald" | "sky" | "amber" | "rose" | "slate";
}

/**
 * Aggregate live collected metrics into distinct (keyword, location) market signals.
 * Period-over-period comparisons stay strictly within matching source types and never
 * mix Google Ads absolute searches with Google Trends 0-100 scores.
 */
export function buildKeywordLocationRelationships(
  metrics: KeywordMetricRead[],
  keywordMap: Map<number, KeywordRead>
): KeywordLocationPairInsight[] {
  const grouped = new Map<string, KeywordMetricRead[]>();
  for (const m of metrics) {
    const key = `${m.keyword_id}:${m.location_id ?? "city"}`;
    const arr = grouped.get(key) || [];
    arr.push(m);
    grouped.set(key, arr);
  }

  const results: KeywordLocationPairInsight[] = [];

  for (const [key, grp] of grouped.entries()) {
    const sorted = grp.slice().sort((a, b) => a.search_period.localeCompare(b.search_period));
    const sample = sorted[sorted.length - 1];
    const kwObj = keywordMap.get(sample.keyword_id);

    const periods = Array.from(new Set(sorted.map((m) => m.search_period))).sort();
    const sources = Array.from(new Set(sorted.map((m) => m.source_type))).sort();

    const volBySource = new Map<string, { period: string; value: number }[]>();
    const trendBySource = new Map<string, { period: string; value: number }[]>();

    for (const m of sorted) {
      if (m.average_monthly_searches !== null) {
        const arr = volBySource.get(m.source_type) || [];
        arr.push({ period: m.search_period, value: m.average_monthly_searches });
        volBySource.set(m.source_type, arr);
      }
      if (m.trend_interest !== null) {
        const arr = trendBySource.get(m.source_type) || [];
        arr.push({ period: m.search_period, value: Number(m.trend_interest) });
        trendBySource.set(m.source_type, arr);
      }
    }

    const bestVolSeries = (volBySource.get("google_ads_api") || []).sort((a, b) =>
      a.period.localeCompare(b.period)
    );

    const trendPriority = ["google_trends_official_alpha", "google_trends_unofficial"];
    let bestTrendSeries: { period: string; value: number }[] = [];
    for (const st of trendPriority) {
      const candidate = (trendBySource.get(st) || []).sort((a, b) =>
        a.period.localeCompare(b.period)
      );
      if (candidate.length >= bestTrendSeries.length && candidate.length > 0) {
        bestTrendSeries = candidate;
      }
    }

    const latestVolume =
      bestVolSeries.length > 0 ? bestVolSeries[bestVolSeries.length - 1].value : null;
    const earliestVolume = bestVolSeries.length >= 2 ? bestVolSeries[0].value : null;
    let volumeChangePct: number | null = null;
    let volDirection: KeywordLocationPairInsight["trendDirection"] | null = null;

    if (earliestVolume !== null && latestVolume !== null) {
      if (earliestVolume > 0) {
        volumeChangePct = Math.round(((latestVolume - earliestVolume) / earliestVolume) * 1000) / 10;
        if (volumeChangePct >= 10) volDirection = "rising";
        else if (volumeChangePct <= -10) volDirection = "declining";
        else volDirection = "stable";
      } else if (latestVolume > 0) {
        volDirection = "rising";
      }
    }

    const latestTrendInterest =
      bestTrendSeries.length > 0 ? bestTrendSeries[bestTrendSeries.length - 1].value : null;
    const earliestTrendInterest = bestTrendSeries.length >= 2 ? bestTrendSeries[0].value : null;
    let trendPointDelta: number | null = null;
    let trendDirectionOnly: KeywordLocationPairInsight["trendDirection"] | null = null;

    if (earliestTrendInterest !== null && latestTrendInterest !== null) {
      trendPointDelta = Math.round((latestTrendInterest - earliestTrendInterest) * 10) / 10;
      if (trendPointDelta >= 8) trendDirectionOnly = "rising";
      else if (trendPointDelta <= -8) trendDirectionOnly = "declining";
      else trendDirectionOnly = "stable";
    }

    const trendDirection: KeywordLocationPairInsight["trendDirection"] =
      volDirection || trendDirectionOnly || "insufficient_data";

    let opportunitySignal = INSUFFICIENT_LABEL;
    let opportunityTone: KeywordLocationPairInsight["opportunityTone"] = "slate";

    if (periods.length < 2 || trendDirection === "insufficient_data") {
      opportunitySignal = "Needs More Monthly History";
      opportunityTone = "amber";
    } else if (
      trendDirection === "rising" &&
      ((latestVolume !== null && latestVolume >= 1000) ||
        (latestTrendInterest !== null && latestTrendInterest >= 70))
    ) {
      opportunitySignal = "Strong Rising Interest";
      opportunityTone = "emerald";
    } else if (trendDirection === "rising") {
      opportunitySignal = "Emerging Growth Signal";
      opportunityTone = "emerald";
    } else if (trendDirection === "stable") {
      opportunitySignal = "Steady Corridor Interest";
      opportunityTone = "sky";
    } else if (trendDirection === "declining") {
      opportunitySignal = "Softening Search Interest";
      opportunityTone = "rose";
    }

    const latestCompRow = sorted
      .slice()
      .reverse()
      .find((m) => m.competition_level !== null || m.competition_index !== null);

    const lastCollectedAt =
      sorted
        .map((m) => m.collected_at)
        .filter(Boolean)
        .sort()
        .slice(-1)[0] || null;

    results.push({
      key,
      keywordId: sample.keyword_id,
      keyword: sample.keyword,
      backendCategory: sample.category,
      propertyCategory: getPropertyCategory(sample.keyword, sample.category),
      locationId: sample.location_id,
      locationName: sample.location_name || "Chennai (City-Wide)",
      periodCount: periods.length,
      earliestPeriod: periods[0],
      latestPeriod: periods[periods.length - 1],
      latestVolume,
      earliestVolume,
      volumeChangePct,
      latestTrendInterest,
      earliestTrendInterest,
      trendPointDelta,
      latestCompetitionLevel: latestCompRow?.competition_level || null,
      latestCompetitionIndex:
        latestCompRow?.competition_index !== null && latestCompRow?.competition_index !== undefined
          ? Number(latestCompRow.competition_index)
          : null,
      sourceTypes: sources,
      lastCollectedAt,
      trendDirection,
      opportunitySignal,
      opportunityTone,
      ...(kwObj ? {} : {}),
    });
  }

  return results.sort((a, b) => {
    const scoreA = (a.latestVolume ?? -1) + (a.latestTrendInterest ?? 0) * 10;
    const scoreB = (b.latestVolume ?? -1) + (b.latestTrendInterest ?? 0) * 10;
    if (scoreB !== scoreA) return scoreB - scoreA;
    return a.keyword.localeCompare(b.keyword);
  });
}

export function filterMetricsByAnalysisFilters(
  metrics: KeywordMetricRead[],
  filters: GlobalSearchAnalysisFilters,
  keywordMap: Map<number, KeywordRead>
): KeywordMetricRead[] {
  const qLower = filters.q.trim().toLowerCase();
  return metrics.filter((m) => {
    if (filters.searchPeriod && m.search_period !== filters.searchPeriod) return false;
    if (filters.locationId && String(m.location_id) !== filters.locationId) return false;
    if (filters.sourceType && m.source_type !== filters.sourceType) return false;
    if (filters.category) {
      const propCat = getPropertyCategory(m.keyword, m.category);
      if (m.category !== filters.category && propCat !== filters.category) return false;
    }
    if (filters.keywordType !== "all") {
      if (classifyKeywordTail(m.keyword) !== filters.keywordType) return false;
    }
    if (qLower) {
      const kwObj = keywordMap.get(m.keyword_id);
      const propCat = getPropertyCategory(m.keyword, m.category);
      const haystack = `${m.keyword} ${m.category} ${propCat} ${m.location_name} ${m.provenance} ${
        kwObj?.description || ""
      }`.toLowerCase();
      if (!haystack.includes(qLower)) return false;
    }
    return true;
  });
}
