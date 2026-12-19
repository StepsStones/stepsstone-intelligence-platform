import React from "react";
import { BarChart3, Coins } from "lucide-react";
import type { BudgetSummaryItem, ExecutionHistoryEntry } from "../../types/intelligence";

interface AutomationChartsProps {
  executions: ExecutionHistoryEntry[];
  budget: BudgetSummaryItem;
}

export const AutomationCharts: React.FC<AutomationChartsProps> = ({ executions, budget }) => {
  const recent = [...executions].slice(0, 8).reverse();
  const maxBar = Math.max(
    1,
    ...recent.map((item) =>
      Math.max(
        item.execution.projects_discovered,
        item.execution.projects_updated,
        item.individual_reports_count
      )
    )
  );

  const monthlyUsdCap = budget.monthly_budget_usd ? Number(budget.monthly_budget_usd) : null;
  const spentUsd = Number(budget.spent_usd || 0);
  const usdPct =
    monthlyUsdCap && monthlyUsdCap > 0 ? Math.min(100, Math.round((spentUsd / monthlyUsdCap) * 100)) : null;

  const monthlyInrCap = budget.monthly_budget_inr ? Number(budget.monthly_budget_inr) : null;
  const spentInr = budget.spent_inr ? Number(budget.spent_inr) : 0;
  const inrPct =
    monthlyInrCap && monthlyInrCap > 0 ? Math.min(100, Math.round((spentInr / monthlyInrCap) * 100)) : null;

  const reqTotal = Math.max(
    1,
    budget.succeeded_requests_count +
      budget.failed_requests_count +
      budget.incomplete_requests_count +
      budget.blocked_requests_count
  );

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      {/* Execution Output Chart */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-brand-600" />
            <h3 className="text-sm font-semibold text-slate-900">Execution Activity History</h3>
          </div>
          <div className="flex items-center gap-3 text-[11px] text-slate-500">
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-brand-600" /> Discovered
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-emerald-500" /> Updated
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2.5 w-2.5 rounded-sm bg-amber-500" /> Reports
            </span>
          </div>
        </div>

        {recent.length === 0 ? (
          <div className="flex h-40 items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 text-xs text-slate-500">
            No automation executions recorded yet. Historical bars appear once cycles run.
          </div>
        ) : (
          <div className="h-40 flex items-end gap-3 pt-4 pb-1 px-2 border border-slate-100 rounded-lg bg-slate-50/50">
            {recent.map((item) => {
              const ex = item.execution;
              const dH = Math.max(4, Math.round((ex.projects_discovered / maxBar) * 96));
              const uH = Math.max(4, Math.round((ex.projects_updated / maxBar) * 96));
              const rH = Math.max(4, Math.round((item.individual_reports_count / maxBar) * 96));
              return (
                <div key={ex.id} className="flex-1 flex flex-col items-center gap-1 min-w-[36px]">
                  <div className="h-24 flex items-end gap-1">
                    <div
                      title={`Discovered: ${ex.projects_discovered}`}
                      style={{ height: `${dH}px` }}
                      className="w-2.5 rounded-t bg-brand-600 transition-all"
                    />
                    <div
                      title={`Updated: ${ex.projects_updated}`}
                      style={{ height: `${uH}px` }}
                      className="w-2.5 rounded-t bg-emerald-500 transition-all"
                    />
                    <div
                      title={`Reports: ${item.individual_reports_count}`}
                      style={{ height: `${rH}px` }}
                      className="w-2.5 rounded-t bg-amber-500 transition-all"
                    />
                  </div>
                  <span className="text-[10px] font-medium text-slate-600 tabular-nums">#{ex.id}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Budget & Request Breakdown Chart */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Coins className="h-4 w-4 text-emerald-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Budget Utilization &amp; Request Outcomes ({budget.billing_month})
            </h3>
          </div>
          <span className="text-[11px] font-medium text-slate-500">
            {budget.tracked_requests_count} tracked calls
          </span>
        </div>

        <div className="space-y-3 text-xs">
          <div>
            <div className="flex justify-between text-slate-600 mb-1">
              <span>Monthly USD Ceiling Usage</span>
              <span className="font-semibold text-slate-900 tabular-nums">
                ${Number(budget.spent_usd).toFixed(4)} /{" "}
                {monthlyUsdCap !== null ? `$${monthlyUsdCap.toFixed(2)}` : "Unconfigured"}
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                style={{ width: `${usdPct ?? 0}%` }}
                className={`h-full rounded-full ${
                  budget.is_budget_exhausted ? "bg-rose-600" : "bg-brand-600"
                }`}
              />
            </div>
          </div>

          <div>
            <div className="flex justify-between text-slate-600 mb-1">
              <span>Monthly INR Ceiling Usage</span>
              <span className="font-semibold text-slate-900 tabular-nums">
                {budget.spent_inr !== null ? `₹${budget.spent_inr}` : "Unavailable"} /{" "}
                {monthlyInrCap !== null ? `₹${monthlyInrCap.toFixed(2)}` : "Unconfigured"}
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                style={{ width: `${inrPct ?? 0}%` }}
                className={`h-full rounded-full ${
                  budget.is_budget_exhausted ? "bg-rose-600" : "bg-emerald-600"
                }`}
              />
            </div>
          </div>

          <div className="pt-1">
            <div className="flex justify-between text-slate-600 mb-1">
              <span>API Request Outcomes</span>
              <span className="tabular-nums text-[11px] text-slate-500">
                {budget.succeeded_requests_count} OK • {budget.failed_requests_count + budget.incomplete_requests_count} Failed •{" "}
                {budget.blocked_requests_count} Blocked
              </span>
            </div>
            <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
              {budget.tracked_requests_count > 0 && (
                <>
                  <div
                    style={{ width: `${(budget.succeeded_requests_count / reqTotal) * 100}%` }}
                    className="bg-emerald-500"
                    title="Succeeded"
                  />
                  <div
                    style={{
                      width: `${
                        ((budget.failed_requests_count + budget.incomplete_requests_count) / reqTotal) *
                        100
                      }%`,
                    }}
                    className="bg-rose-500"
                    title="Failed / Incomplete"
                  />
                  <div
                    style={{ width: `${(budget.blocked_requests_count / reqTotal) * 100}%` }}
                    className="bg-amber-500"
                    title="Budget Blocked"
                  />
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
