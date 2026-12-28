import React from "react";
import { RotateCcw } from "lucide-react";
import {
  DEFAULT_RADIUS_KM,
  RADIUS_PRESETS_KM,
  radiusCoverageAreaKm2,
} from "./locationGeoUtils";

interface RadiusSelectorProps {
  radiusKm: number;
  onChangeRadius: (radiusKm: number) => void;
  compact?: boolean;
}

export const RadiusSelector: React.FC<RadiusSelectorProps> = ({
  radiusKm,
  onChangeRadius,
  compact = false,
}) => {
  const areaKm2 = radiusCoverageAreaKm2(radiusKm);

  return (
    <div className={`flex flex-col gap-2 ${compact ? "" : "rounded-xl border border-lux-border bg-white p-3"}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
            Search Radius
          </span>
          <span className="rounded-full bg-[#174B37]/10 px-2 py-0.5 text-[11px] font-bold text-[#174B37] tabular-nums">
            {radiusKm} km
          </span>
          <span className="text-[10.5px] text-slate-500 tabular-nums">
            ({areaKm2.toFixed(1)} km²)
          </span>
        </div>

        {radiusKm !== DEFAULT_RADIUS_KM && (
          <button
            type="button"
            onClick={() => onChangeRadius(DEFAULT_RADIUS_KM)}
            className="inline-flex items-center gap-1 rounded-md border border-lux-border bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 transition hover:border-[#B69A65] hover:text-[#174B37]"
            title="Reset radius to default 5 km"
          >
            <RotateCcw className="h-2.5 w-2.5" />
            Reset 5 km
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1">
        {RADIUS_PRESETS_KM.map((preset) => {
          const active = radiusKm === preset;
          return (
            <button
              key={preset}
              type="button"
              onClick={() => onChangeRadius(preset)}
              aria-pressed={active}
              className={`rounded-lg px-2 py-1 text-[11px] font-semibold transition tabular-nums ${
                active
                  ? "bg-[#174B37] text-white shadow-sm"
                  : "border border-lux-border bg-white text-slate-700 hover:border-[#B69A65] hover:text-[#174B37]"
              }`}
            >
              {preset} km
            </button>
          );
        })}
      </div>

      <div className="flex items-center gap-2.5">
        <span className="text-[10px] text-slate-400 tabular-nums">1 km</span>
        <input
          type="range"
          min={1}
          max={25}
          step={1}
          value={radiusKm}
          onChange={(e) => onChangeRadius(Number(e.target.value))}
          aria-label="Custom search radius in kilometers"
          className="h-1.5 flex-1 cursor-pointer appearance-none rounded-lg bg-slate-200 accent-[#174B37]"
        />
        <span className="text-[10px] text-slate-400 tabular-nums">25 km</span>
      </div>
    </div>
  );
};
