import React from "react";
import { MapPin, Navigation } from "lucide-react";
import type { NearbyLocationItem } from "./locationGeoUtils";

interface NearbyLocationPanelProps {
  selectedName: string;
  radiusKm: number;
  items: NearbyLocationItem[];
  onSelectLocation: (locationId: number) => void;
}

export const NearbyLocationPanel: React.FC<NearbyLocationPanelProps> = ({
  selectedName,
  radiusKm,
  items,
  onSelectLocation,
}) => {
  const nearbyOnly = items.filter((item) => !item.isSelected && item.isWithinRadius);

  return (
    <div className="rounded-2xl border border-lux-border bg-white p-4 shadow-sm">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-[#242424]">
            Nearby Monitored Locations
          </h3>
          <p className="text-[11px] text-slate-500">
            Within {radiusKm} km straight-line distance from {selectedName}
          </p>
        </div>
        <span className="rounded-full bg-[#174B37]/10 px-2.5 py-0.5 text-[11px] font-bold text-[#174B37] tabular-nums">
          {nearbyOnly.length} found
        </span>
      </div>

      {nearbyOnly.length === 0 ? (
        <div className="rounded-xl border border-dashed border-lux-border bg-lux-ivory/50 px-3 py-4 text-center text-xs text-slate-500">
          No other monitored locations fall within {radiusKm} km of {selectedName}.
          Try increasing the radius (e.g., 10 km or 15 km).
        </div>
      ) : (
        <div className="space-y-1.5">
          {nearbyOnly.map((item) => (
            <button
              key={item.location.location_id}
              type="button"
              onClick={() => onSelectLocation(item.location.location_id)}
              className="flex w-full items-center justify-between gap-2 rounded-xl border border-lux-border bg-lux-ivory/40 px-3 py-2 text-left text-xs transition hover:border-[#B69A65] hover:bg-lux-gold-soft/40"
            >
              <div className="flex min-w-0 items-center gap-2">
                <MapPin className="h-3.5 w-3.5 shrink-0 text-[#174B37]" />
                <div className="min-w-0">
                  <div className="truncate font-semibold text-[#242424]">
                    {item.location.location_name}
                  </div>
                  <div className="truncate text-[10px] text-slate-500">
                    {item.location.tracked_keyword_count} tracked keywords
                    {item.location.mean_monthly_searches != null
                      ? ` · Avg ${Math.round(
                          Number(item.location.mean_monthly_searches)
                        ).toLocaleString()}/mo`
                      : ""}
                  </div>
                </div>
              </div>
              <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[10.5px] font-semibold text-[#174B37] ring-1 ring-lux-border tabular-nums">
                <Navigation className="h-2.5 w-2.5" />
                {item.distanceKm.toFixed(1)} km
              </span>
            </button>
          ))}
        </div>
      )}

      <p className="mt-2.5 text-[10px] leading-relaxed text-slate-400">
        Monitored locations are StepsStone-tracked markets only and are distinct from
        other localities visible on the basemap.
      </p>
    </div>
  );
};
