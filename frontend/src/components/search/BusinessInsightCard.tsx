import React from "react";
import { Briefcase, TrendingUp } from "lucide-react";

interface BusinessInsightCardProps {
  title: string;
  scope: string;
  supportingKeywords: string[];
  volumeLabel: string;
  trendLabel: string;
  implication: string;
  department: string;
  nextAction: string;
  limitation: string;
}

export const BusinessInsightCard: React.FC<BusinessInsightCardProps> = ({
  title,
  scope,
  supportingKeywords,
  volumeLabel,
  trendLabel,
  implication,
  department,
  nextAction,
  limitation,
}) => (
  <div className="flex flex-col justify-between rounded-2xl border border-lux-border bg-white p-4 shadow-sm">
    <div>
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-serif text-sm font-bold text-lux-coffee">{title}</h3>
        <span className="shrink-0 rounded-full bg-lux-gold-soft px-2 py-0.5 text-[10px] font-semibold text-lux-coffee">
          {scope}
        </span>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-lux-muted">
        <span className="font-semibold text-lux-ink">{volumeLabel}</span>
        <span>·</span>
        <span className="inline-flex items-center gap-1 font-medium text-lux-pos">
          <TrendingUp className="h-3 w-3" /> {trendLabel}
        </span>
      </div>
      <p className="mt-2 text-xs leading-relaxed text-lux-ink">{implication}</p>
      {supportingKeywords.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {supportingKeywords.slice(0, 4).map((kw) => (
            <span
              key={kw}
              className="rounded-md border border-lux-border bg-lux-ivory px-2 py-0.5 text-[10px] font-medium text-lux-coffee"
            >
              {kw}
            </span>
          ))}
        </div>
      )}
    </div>

    <div className="mt-3 space-y-1 border-t border-lux-border pt-2.5 text-[11px]">
      <div className="flex items-center gap-1.5 text-lux-coffee">
        <Briefcase className="h-3 w-3 text-lux-gold" />
        <strong>{department}:</strong> {nextAction}
      </div>
      <p className="text-[10px] text-lux-muted">{limitation}</p>
    </div>
  </div>
);
