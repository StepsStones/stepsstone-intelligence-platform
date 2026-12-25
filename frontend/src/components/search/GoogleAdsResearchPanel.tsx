import React, { useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, Search, ShieldCheck } from "lucide-react";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type {
  GoogleAdsKeywordResultRead,
  GoogleAdsStatusResponse,
  SearchLocationSummaryRead,
} from "../../types/searchIntelligence";

interface GoogleAdsResearchPanelProps {
  status: GoogleAdsStatusResponse | null;
  locations: SearchLocationSummaryRead[];
  onPersisted?: () => Promise<void> | void;
}

const formatMicros = (value: number | null): string => {
  if (value === null || value === undefined) return "—";
  return `₹${(value / 1_000_000).toFixed(2)}`;
};

export const GoogleAdsResearchPanel: React.FC<GoogleAdsResearchPanelProps> = ({
  status,
  locations,
  onPersisted,
}) => {
  const [mode, setMode] = useState<"ideas" | "historical">("ideas");
  const [seedInput, setSeedInput] = useState("plots in Chennai");
  const [locationId, setLocationId] = useState<string>("");
  const [persist, setPersist] = useState(true);
  const [pageSize, setPageSize] = useState(20);

  const [results, setResults] = useState<GoogleAdsKeywordResultRead[]>([]);
  const [nextPageToken, setNextPageToken] = useState<string | null>(null);
  const [geosUsed, setGeosUsed] = useState<string[]>([]);
  const [saveSummary, setSaveSummary] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const parseKeywords = (): string[] =>
    seedInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const runSearch = async (pageToken: string | null = null, append = false) => {
    const keywords = parseKeywords();
    if (keywords.length === 0) {
      setError("Enter at least one seed keyword (comma-separated for multiple).");
      return;
    }

    if (append) {
      setLoadingMore(true);
    } else {
      setLoading(true);
      setSaveSummary(null);
    }
    setError(null);

    try {
      const selectedLocId = locationId ? Number(locationId) : null;
      if (mode === "ideas") {
        const res = await searchIntelligenceClient.generateGoogleAdsKeywordIdeas({
          keywords,
          location_id: selectedLocId,
          page_size: pageSize,
          page_token: pageToken,
          max_pages: 1,
          persist,
        });
        setResults((prev) => (append ? [...prev, ...res.items] : res.items));
        setNextPageToken(res.next_page_token);
        setGeosUsed(res.geo_target_constants);
        if (persist) {
          setSaveSummary(
            `Saved to PostgreSQL: ${res.keywords_created} new keyword(s), ${res.metrics_saved} new metric row(s), ${res.duplicates_skipped} duplicate(s) skipped.`
          );
          if (onPersisted) await onPersisted();
        }
      } else {
        const res = await searchIntelligenceClient.getGoogleAdsHistoricalMetrics({
          keywords,
          location_id: selectedLocId,
          persist,
        });
        setResults(res.items);
        setNextPageToken(null);
        setGeosUsed(res.geo_target_constants);
        if (persist) {
          setSaveSummary(
            `Saved to PostgreSQL: ${res.keywords_created} new keyword(s), ${res.metrics_saved} new metric row(s), ${res.duplicates_skipped} duplicate(s) skipped.`
          );
          if (onPersisted) await onPersisted();
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google Ads keyword research failed.");
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(null, false);
  };

  const isConfigured = Boolean(status?.configured);

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-col justify-between gap-3 border-b border-slate-100 pb-3.5 sm:flex-row sm:items-center">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Search className="h-4 w-4 text-brand-600" />
            <h2 className="text-sm font-bold text-slate-900">
              Google Ads Keyword Research ({status?.api_version || "v26"})
            </h2>
            {isConfigured ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                <CheckCircle2 className="h-3 w-3" />
                Connected {status?.customer_id_masked ? `(${status.customer_id_masked})` : ""}
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                Not Configured
              </span>
            )}
            <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[10px] font-semibold text-sky-700">
              <ShieldCheck className="h-3 w-3" />
              Read-Only
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Chennai & locality-wise keyword ideas, historical search volumes, competition index, and
            top-of-page bid estimates directly from Google Ads REST API {status?.api_version || "v26"}.
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs font-semibold">
          <button
            type="button"
            onClick={() => {
              setMode("ideas");
              setNextPageToken(null);
            }}
            className={`rounded-md px-3 py-1.5 transition ${
              mode === "ideas"
                ? "bg-white text-brand-700 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Keyword Ideas
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("historical");
              setNextPageToken(null);
            }}
            className={`rounded-md px-3 py-1.5 transition ${
              mode === "historical"
                ? "bg-white text-brand-700 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Historical Metrics
          </button>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="mt-4 space-y-3">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="md:col-span-6">
            <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Seed Keywords (comma-separated)
            </label>
            <input
              type="text"
              value={seedInput}
              onChange={(e) => setSeedInput(e.target.value)}
              placeholder="e.g. plots in OMR Chennai, DTCP approved plots"
              className="h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-900 focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div className="md:col-span-3">
            <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Chennai Locality
            </label>
            <select
              value={locationId}
              onChange={(e) => setLocationId(e.target.value)}
              className="h-9 w-full rounded-lg border border-slate-300 bg-white px-2.5 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
            >
              <option value="">Chennai (Default Geo)</option>
              {locations.map((loc) => (
                <option key={loc.location_id} value={String(loc.location_id)}>
                  {loc.location_name}
                </option>
              ))}
            </select>
          </div>

          {mode === "ideas" ? (
            <div className="md:col-span-1">
              <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Page
              </label>
              <select
                value={pageSize}
                onChange={(e) => setPageSize(Number(e.target.value))}
                className="h-9 w-full rounded-lg border border-slate-300 bg-white px-2 text-xs text-slate-800 focus:border-brand-500 focus:outline-none"
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
              </select>
            </div>
          ) : (
            <div className="hidden md:col-span-1 md:block" />
          )}

          <div className="flex items-end md:col-span-2">
            <button
              type="submit"
              disabled={loading || !isConfigured}
              className="inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-lg bg-brand-600 px-3 text-xs font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
            >
              {loading ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Fetching...
                </>
              ) : (
                <>
                  <Search className="h-3.5 w-3.5" />
                  Run Research
                </>
              )}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
          <label className="inline-flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={persist}
              onChange={(e) => setPersist(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
            />
            <span>Save keyword research results to PostgreSQL dashboard</span>
          </label>
          {geosUsed.length > 0 && (
            <span className="text-[11px] text-slate-500">
              Geo Target: <strong className="text-slate-700">{geosUsed.join(", ")}</strong>
            </span>
          )}
        </div>
      </form>

      {error && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {saveSummary && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{saveSummary}</span>
        </div>
      )}

      {results.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Keyword</th>
                <th className="px-3 py-2.5 text-right">Avg Monthly Searches</th>
                <th className="px-3 py-2.5">Competition (Index)</th>
                <th className="px-3 py-2.5 text-right">Top-of-Page Bid (Low – High)</th>
                <th className="px-4 py-2.5 text-right">Monthly History</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {results.map((item, idx) => (
                <tr key={`${item.keyword}-${idx}`} className="hover:bg-slate-50/70">
                  <td className="px-4 py-2.5 font-semibold text-slate-900">{item.keyword}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums text-slate-800">
                    {item.average_monthly_searches !== null
                      ? item.average_monthly_searches.toLocaleString()
                      : "—"}
                  </td>
                  <td className="px-3 py-2.5 text-slate-700">
                    {item.competition_level || "—"}
                    {item.competition_index !== null ? ` (${item.competition_index})` : ""}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums text-slate-700">
                    {formatMicros(item.low_top_of_page_bid_micros)} –{" "}
                    {formatMicros(item.high_top_of_page_bid_micros)}
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-slate-600">
                    {item.monthly_volumes.length} mo
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {mode === "ideas" && nextPageToken && (
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/60 px-4 py-2.5 text-xs">
              <span className="text-slate-600">Showing {results.length} keyword ideas</span>
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => runSearch(nextPageToken, true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {loadingMore && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Load Next Page
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
