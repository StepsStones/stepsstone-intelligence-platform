import React, { useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2, Search, X } from "lucide-react";
import { searchIntelligenceClient } from "../../api/searchIntelligenceClient";
import type { KeywordRead } from "../../types/searchIntelligence";

interface BulkResearchModalProps {
  title: string;
  keywords: KeywordRead[];
  onClose: () => void;
  onComplete: () => void;
}

const AUDIENCE_LABELS: Record<string, string> = {
  "geoTargetConstants/1007809": "Chennai City",
  "geoTargetConstants/20469": "Tamil Nadu State",
  "geoTargetConstants/2356": "India",
};

const BATCH_SIZE = 20;

export const BulkResearchModal: React.FC<BulkResearchModalProps> = ({
  title,
  keywords,
  onClose,
  onComplete,
}) => {
  const [adminConfirmed, setAdminConfirmed] = useState(false);
  const [overrideRetryPolicy, setOverrideRetryPolicy] = useState(false);
  const [running, setRunning] = useState(false);
  const [finished, setFinished] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState({
    collected: 0,
    unavailable: 0,
    failed: 0,
    processed: 0,
  });

  const unavailableCount = useMemo(
    () => keywords.filter((k) => k.collection_status === "unavailable").length,
    [keywords]
  );

  // Group by geographic search audience so incompatible geos are never mixed
  const geoGroups = useMemo(() => {
    const map = new Map<string, KeywordRead[]>();
    for (const kw of keywords) {
      const geo = kw.target_geo_constant || "geoTargetConstants/1007809";
      const list = map.get(geo) || [];
      list.push(kw);
      map.set(geo, list);
    }
    return Array.from(map.entries());
  }, [keywords]);

  const estimatedOps = useMemo(
    () =>
      geoGroups.reduce(
        (sum, [, list]) => sum + Math.ceil(list.length / BATCH_SIZE),
        0
      ),
    [geoGroups]
  );

  const canStart =
    keywords.length > 0 &&
    adminConfirmed &&
    (unavailableCount === 0 || overrideRetryPolicy) &&
    !running;

  const pct =
    keywords.length > 0
      ? Math.round((progress.processed / keywords.length) * 100)
      : 0;
  const remaining = Math.max(0, keywords.length - progress.processed);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    let collected = 0;
    let unavailable = 0;
    let failed = 0;
    let processed = 0;

    for (const [geo, groupKws] of geoGroups) {
      for (let i = 0; i < groupKws.length; i += BATCH_SIZE) {
        const batch = groupKws.slice(i, i + BATCH_SIZE);
        try {
          const res = await searchIntelligenceClient.researchCustomKeywords({
            keywords: batch.map((k) => k.keyword),
            location_id: null,
            geo_target_constant: geo,
            include_related: false,
            confirmed: true,
          });
          const items = (res.results || []) as any[];
          const toSave = items
            .filter((r) => r.monthly_search_volumes?.length > 0)
            .map((r) => {
              const orig = batch.find(
                (b) => b.keyword.toLowerCase() === r.keyword.toLowerCase()
              );
              return {
                ...r,
                category: orig?.category || "General Property",
                location_id: orig?.location_id ?? null,
                geo_target_constant: geo,
              };
            });

          if (toSave.length > 0) {
            await searchIntelligenceClient.saveCustomKeywords({ items: toSave });
          }

          collected += toSave.length;
          unavailable += Math.max(0, batch.length - toSave.length);
        } catch (err) {
          failed += batch.length;
          setError(
            err instanceof Error
              ? err.message
              : "A batch failed during read-only Google Ads research."
          );
        }
        processed += batch.length;
        setProgress({ collected, unavailable, failed, processed });
      }
    }

    setRunning(false);
    setFinished(true);
    onComplete();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]">
      <div
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-lux-border bg-white shadow-2xl"
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="flex items-center justify-between bg-[#174B37] px-5 py-3.5 text-white">
          <h2 className="font-serif text-base font-bold">{title}</h2>
          <button
            type="button"
            disabled={running}
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1 text-white/80 hover:bg-white/15 hover:text-white disabled:opacity-40"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 p-5 text-xs">
          <div className="grid grid-cols-3 gap-2.5 text-center">
            <div className="rounded-xl border border-lux-border bg-lux-ivory/50 p-2.5">
              <div className="text-[10px] font-semibold uppercase text-slate-500">
                Keywords
              </div>
              <div className="mt-0.5 text-lg font-bold text-[#174B37] tabular-nums">
                {keywords.length}
              </div>
            </div>
            <div className="rounded-xl border border-lux-border bg-lux-ivory/50 p-2.5">
              <div className="text-[10px] font-semibold uppercase text-slate-500">
                Audiences
              </div>
              <div className="mt-0.5 text-lg font-bold text-[#174B37] tabular-nums">
                {geoGroups.length}
              </div>
            </div>
            <div className="rounded-xl border border-lux-border bg-lux-ivory/50 p-2.5">
              <div className="text-[10px] font-semibold uppercase text-slate-500">
                Est. API Ops
              </div>
              <div className="mt-0.5 text-lg font-bold text-[#B69A65] tabular-nums">
                {estimatedOps}
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-lux-border bg-white p-3">
            <div className="mb-1.5 text-[10.5px] font-semibold uppercase text-slate-500">
              Geographic Search Audiences
            </div>
            <div className="flex flex-wrap gap-1.5">
              {geoGroups.map(([geo, list]) => (
                <span
                  key={geo}
                  className="rounded-full bg-[#174B37]/10 px-2.5 py-0.5 text-[11px] font-semibold text-[#174B37]"
                >
                  {AUDIENCE_LABELS[geo] || geo}: {list.length} kw
                </span>
              ))}
            </div>
          </div>

          {unavailableCount > 0 && (
            <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/80 p-3 text-amber-950">
              <input
                type="checkbox"
                checked={overrideRetryPolicy}
                disabled={running || finished}
                onChange={(e) => setOverrideRetryPolicy(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 rounded accent-[#174B37]"
              />
              <span>
                <strong>90-Day Retry Policy Override:</strong> {unavailableCount} selected
                keyword(s) are currently marked <em>Unavailable</em>. Approve overriding the
                quarterly retry policy for these keywords.
              </span>
            </label>
          )}

          {!finished && (
            <label className="flex cursor-pointer items-start gap-2 text-slate-700">
              <input
                type="checkbox"
                checked={adminConfirmed}
                disabled={running}
                onChange={(e) => setAdminConfirmed(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 rounded accent-[#174B37]"
              />
              <span>
                I confirm executing <strong>{estimatedOps}</strong> read-only Google Ads API
                batch request(s) as an authorized administrator. No campaign changes or paid
                OpenAI calls will occur.
              </span>
            </label>
          )}

          {(running || finished) && (
            <div className="space-y-2 rounded-xl border border-lux-border bg-lux-ivory/40 p-3">
              <div className="flex items-center justify-between text-[11px] font-semibold text-[#174B37]">
                <span>{finished ? "Collection Complete" : "Running Read-Only Batches..."}</span>
                <span className="tabular-nums">{pct}%</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
                <div
                  className="h-full rounded-full bg-[#174B37] transition-all duration-300"
                  style={{ width: `${pct}%` }}
                />
              </div>
              <div className="grid grid-cols-4 gap-2 pt-1 text-center text-[10.5px]">
                <div>
                  <span className="font-bold text-emerald-700 tabular-nums">
                    {progress.collected}
                  </span>{" "}
                  Collected
                </div>
                <div>
                  <span className="font-bold text-amber-700 tabular-nums">
                    {progress.unavailable}
                  </span>{" "}
                  Unavailable
                </div>
                <div>
                  <span className="font-bold text-rose-700 tabular-nums">
                    {progress.failed}
                  </span>{" "}
                  Failed
                </div>
                <div>
                  <span className="font-bold text-slate-700 tabular-nums">
                    {remaining}
                  </span>{" "}
                  Remaining
                </div>
              </div>
            </div>
          )}

          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {finished && !error && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Finished processing {keywords.length} keyword(s). Existing valid historical
                records were preserved.
              </span>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-lux-border bg-lux-ivory/40 px-5 py-3">
          <button
            type="button"
            disabled={running}
            onClick={onClose}
            className="h-8 rounded-lg border border-lux-border bg-white px-3 text-xs font-semibold text-slate-600 hover:bg-lux-ivory disabled:opacity-45"
          >
            {finished ? "Close" : "Cancel"}
          </button>
          {!finished && (
            <button
              type="button"
              disabled={!canStart}
              onClick={handleRun}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#174B37] px-4 text-xs font-bold text-white shadow-sm hover:bg-[#174B37]/90 disabled:opacity-45"
            >
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              Start Confirmed Research
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
