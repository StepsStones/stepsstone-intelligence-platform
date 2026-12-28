import React from "react";

interface MapLegendProps {
  showInfra?: boolean;
  radiusKm?: number;
}

export const MapLegend: React.FC<MapLegendProps> = ({
  showInfra = false,
  radiusKm,
}) => {
  return (
    <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1.5 text-[10.5px] text-slate-600">
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full border border-white bg-[#B69A65] shadow-sm ring-2 ring-[#B69A65]/30" />
        Selected
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full border border-white bg-[#174B37] shadow-sm" />
        Nearby (in radius)
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full border border-white bg-slate-400 opacity-70" />
        Outside radius
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="inline-block h-3 w-3 rounded-full border border-dashed border-[#174B37] bg-[#174B37]/10" />
        {radiusKm ? `${radiusKm} km radius` : "Radius boundary"}
      </span>
      {showInfra && (
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2.5 w-2.5 rotate-45 border border-white bg-sky-600 shadow-sm" />
          Infrastructure
        </span>
      )}
    </div>
  );
};
