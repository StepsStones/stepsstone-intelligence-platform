import React from "react";
import { motion } from "framer-motion";
import {
  CheckCircle2,
  Clock,
  Hammer,
  Layers,
  MapPin,
  Sparkles,
} from "lucide-react";
import type { DashboardSummary } from "../types/intelligence";

interface SummaryCardsProps {
  summary: DashboardSummary | null;
  activeCorridorsCount: number;
}

export const SummaryCards: React.FC<SummaryCardsProps> = ({
  summary,
  activeCorridorsCount,
}) => {
  const cards = [
    {
      id: "total",
      label: "Total Tracked Projects",
      value: summary?.total_projects ?? 0,
      icon: Layers,
      iconClasses: "bg-ss-primary-soft text-ss-primary",
    },
    {
      id: "corridors",
      label: "Active Monitored Corridors",
      value: activeCorridorsCount,
      icon: MapPin,
      iconClasses: "bg-[#FDF3E7] text-[#C86D18]",
    },
    {
      id: "ongoing",
      label: "Ongoing Projects",
      value: summary?.ongoing_projects ?? 0,
      icon: Hammer,
      iconClasses: "bg-emerald-50 text-emerald-700",
    },
    {
      id: "new",
      label: "Newly Announced",
      value: summary?.newly_announced_projects ?? 0,
      icon: Sparkles,
      iconClasses: "bg-sky-50 text-sky-700",
    },
    {
      id: "awaiting_approval",
      label: "Awaiting Approval",
      value: summary?.awaiting_approval_projects ?? 0,
      icon: Clock,
      iconClasses: "bg-amber-50 text-amber-700",
    },
    {
      id: "completed",
      label: "Completed Projects",
      value: summary?.completed_projects ?? 0,
      icon: CheckCircle2,
      iconClasses: "bg-indigo-50 text-indigo-700",
    },
  ];

  return (
    <section aria-label="Primary portfolio metrics">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        {cards.map((card, idx) => {
          const Icon = card.icon;
          return (
            <motion.div
              key={card.id}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.18, delay: idx * 0.025 }}
              className="flex flex-col justify-between rounded-2xl border border-ss-border bg-white p-4 shadow-[0_1px_2px_rgba(23,43,58,0.04)]"
            >
              <div className="flex items-start justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-ss-muted leading-snug">
                  {card.label}
                </span>
                <span className={`shrink-0 rounded-xl p-2 ${card.iconClasses}`}>
                  <Icon className="h-4 w-4" />
                </span>
              </div>

              <div className="mt-3">
                <span className="font-display text-2xl font-bold tracking-tight text-ss-ink tabular-nums">
                  {card.value}
                </span>
              </div>
            </motion.div>
          );
        })}
      </div>
    </section>
  );
};
