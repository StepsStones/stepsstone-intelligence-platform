import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  Cpu,
  KeyRound,
  Loader2,
  Lock,
  Play,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import { apiClient } from "../api/client";
import type { ResearchPreflightPreview } from "../types/intelligence";

interface ResearchAuthDialogProps {
  open: boolean;
  selectedLocations: string[];
  activeCorridorsCount: number;
  isRunning: boolean;
  onClose: () => void;
  onConfirm: (adminKey: string) => Promise<void>;
}

export const ResearchAuthDialog: React.FC<ResearchAuthDialogProps> = ({
  open,
  selectedLocations,
  activeCorridorsCount,
  isRunning,
  onClose,
  onConfirm,
}) => {
  const [adminKey, setAdminKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [loadingPreflight, setLoadingPreflight] = useState(false);
  const [preflight, setPreflight] = useState<ResearchPreflightPreview | null>(null);
  const [preflightError, setPreflightError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setAdminKey("");
      setError(null);
      setSubmitting(false);
      setPreflightError(null);
      return;
    }

    let cancelled = false;
    setLoadingPreflight(true);
    setPreflightError(null);
    apiClient
      .getResearchPreflight(selectedLocations)
      .then((res) => {
        if (!cancelled) setPreflight(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setPreflight(null);
          setPreflightError(
            err instanceof Error
              ? err.message
              : "Unable to verify backend budget preflight."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingPreflight(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, selectedLocations]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting || isRunning) return;

    const trimmed = adminKey.trim();
    if (!trimmed) {
      setError("Enter your Session Automation Admin Key to authorize execution.");
      return;
    }
    if (preflight && !preflight.allowed) {
      setError(
        preflight.reason ||
          "Backend budget/safety preflight blocked execution. Resolve configuration before running."
      );
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      onClose();
      await onConfirm(trimmed);
    } finally {
      setSubmitting(false);
    }
  };

  const corridorSummaryText =
    selectedLocations.length > 0
      ? selectedLocations.join(", ")
      : `All ${activeCorridorsCount} Active Monitored Corridors`;

  const blockedByPreflight = Boolean(
    preflightError || (!loadingPreflight && preflight && !preflight.allowed)
  );

  return (
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="research-auth-title"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 bg-[#172B3A]/45 backdrop-blur-[2px]"
          />

          <motion.div
            initial={{ opacity: 0, scale: 0.96, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            transition={{ duration: 0.16 }}
            className="relative z-10 max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-ss-border bg-white shadow-2xl"
          >
            <div className="flex items-start justify-between border-b border-ss-border px-5 py-4">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-ss-primary-soft text-ss-primary">
                  <Lock className="h-4 w-4" />
                </div>
                <div>
                  <h2 id="research-auth-title" className="text-sm font-bold text-ss-ink">
                    Confirm Manual Infrastructure Research
                  </h2>
                  <p className="text-[11px] text-ss-muted">
                    Single-request Astra execution · Opening this dialog makes zero paid calls
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close confirmation dialog"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ss-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 p-5">
              {/* Summary Grid */}
              <div className="space-y-2.5 rounded-xl border border-ss-border bg-[#F8FAFB] p-3.5 text-xs">
                <div className="flex items-start justify-between gap-3">
                  <span className="shrink-0 text-ss-muted">Selected Corridor Scope</span>
                  <span className="text-right font-semibold text-ss-ink">
                    {corridorSummaryText}
                  </span>
                </div>

                <div className="flex items-center justify-between gap-3">
                  <span className="text-ss-muted">Configured Astra Model</span>
                  <span className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 font-mono text-[11px] font-semibold text-ss-ink border border-ss-border">
                    <Cpu className="h-3 w-3 text-ss-primary" />
                    {preflight?.model_name || "gpt-6.2-astra"}
                  </span>
                </div>

                <div className="border-t border-slate-200/80 pt-2">
                  <div className="text-[11px] font-semibold text-ss-muted mb-0.5">
                    Research Purpose
                  </div>
                  <p className="text-[11px] leading-relaxed text-ss-ink">
                    Discover newly announced &amp; updated Chennai corridor infrastructure,
                    verify existing project statuses/timelines/costs, attach official sources,
                    run duplicate detection, and update StepsStone corridor intelligence.
                  </p>
                </div>

                <div className="flex items-center justify-between gap-3 border-t border-slate-200/80 pt-2">
                  <span className="text-ss-muted">Maximum Request Budget</span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-ss-primary-soft px-2.5 py-0.5 text-[11px] font-bold text-ss-primary">
                    ₹{preflight?.execution_budget_cap_inr || "50.00"} Hard Cap (1 Request)
                  </span>
                </div>

                <div className="flex items-center justify-between gap-3">
                  <span className="text-ss-muted">Estimated Max Cost</span>
                  {loadingPreflight ? (
                    <span className="inline-flex items-center gap-1 text-[11px] text-ss-muted">
                      <Loader2 className="h-3 w-3 animate-spin" /> Checking preflight...
                    </span>
                  ) : preflight?.estimated_max_inr ? (
                    <span className="font-semibold text-ss-ink tabular-nums">
                      Up to ₹{preflight.estimated_max_inr}{" "}
                      <span className="font-normal text-ss-muted">
                        (Safe ceiling ₹{preflight.safe_target_inr || "45.00"} ·{" "}
                        {preflight.web_search_call_limit ?? 0} web searches)
                      </span>
                    </span>
                  ) : (
                    <span className="font-semibold text-amber-700">
                      Unavailable (Backend pricing / FX rate unconfigured)
                    </span>
                  )}
                </div>
              </div>

              {/* API Credit Consumption Warning */}
              <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-[11px] text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div>
                  <span className="font-bold">Paid API Credit Notice:</span> Confirming executes
                  one live OpenAI Responses API ({preflight?.model_name || "gpt-6.2-astra"} with{" "}
                  <code className="font-mono">web_search</code>) request and consumes API credits.
                  Retries are disabled (<code className="font-mono">max_retries=0</code>).
                </div>
              </div>

              {/* Fail-Closed Preflight Limitation / Block Notice */}
              {blockedByPreflight && (
                <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-[11px] text-rose-800">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                  <div>
                    <div className="font-bold">Backend Safety Block Active (Execution Prevented)</div>
                    <p className="mt-0.5 leading-relaxed">
                      {preflightError ||
                        preflight?.reason ||
                        "Strict ₹50 budget verification could not be confirmed."}
                    </p>
                  </div>
                </div>
              )}

              {/* Admin Key Authorization */}
              <div>
                <label
                  htmlFor="modal-admin-key"
                  className="mb-1.5 block text-xs font-semibold text-ss-ink"
                >
                  Session Automation Admin Key
                </label>
                <div className="relative">
                  <KeyRound className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                  <input
                    id="modal-admin-key"
                    type="password"
                    autoFocus
                    autoComplete="off"
                    value={adminKey}
                    onChange={(e) => setAdminKey(e.target.value)}
                    placeholder="Enter X-Automation-Admin-Key..."
                    className="h-10 w-full rounded-xl border border-slate-300 bg-white pl-9 pr-3 text-xs text-ss-ink placeholder-slate-400 focus:border-ss-primary focus:outline-none focus:ring-1 focus:ring-ss-primary"
                  />
                </div>
                <p className="mt-1.5 flex items-center gap-1 text-[11px] text-ss-muted">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-ss-primary" />
                  <span>Verified on backend only; never persisted in browser storage.</span>
                </p>
                {error && <p className="mt-1.5 text-xs font-medium text-rose-600">{error}</p>}
              </div>

              <div className="flex items-center justify-end gap-2 border-t border-ss-border pt-3">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting || isRunning || loadingPreflight || blockedByPreflight}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-ss-primary px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-ss-primary-dark disabled:cursor-not-allowed disabled:opacity-55"
                >
                  {submitting || isRunning ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  Confirm &amp; Run Research
                </button>
              </div>
            </form>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
};
