import React from "react";
import { Info } from "lucide-react";

interface ExecutiveKPICardProps {
  label: string;
  value: string | number;
  subtitle?: string;
  tooltip?: string;
  accent?: "coffee" | "gold" | "pos" | "neg";
  onClick?: () => void;
}

export const ExecutiveKPICard: React.FC<ExecutiveKPICardProps> = ({
  label,
  value,
  subtitle,
  tooltip,
  accent = "coffee",
  onClick,
}) => {
  const valueColor =
    accent === "gold"
      ? "text-lux-gold"
      : accent === "pos"
      ? "text-lux-pos"
      : accent === "neg"
      ? "text-lux-neg"
      : "text-lux-coffee";

  return (
    <button
      type="button"
      onClick={onClick}
      title={tooltip}
      className={`group flex w-full flex-col justify-between rounded-2xl border border-lux-border bg-white p-4 text-left shadow-sm transition ${
        onClick ? "cursor-pointer hover:border-lux-gold hover:shadow-md" : "cursor-default"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-lux-muted">
          {label}
        </span>
        {tooltip && <Info className="h-3.5 w-3.5 shrink-0 text-lux-gold/70" />}
      </div>
      <div className={`mt-2 font-sans text-2xl font-bold tabular-nums ${valueColor}`}>
        {value}
      </div>
      {subtitle && <div className="mt-1 text-[11px] text-lux-muted">{subtitle}</div>}
    </button>
  );
};
