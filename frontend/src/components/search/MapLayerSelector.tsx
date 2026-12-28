import React, { useEffect, useRef, useState } from "react";
import { Layers } from "lucide-react";

export interface MapLayerState {
  monitoredLocations: boolean;
  nearbyHighlight: boolean;
  corridors: boolean;
  infrastructure: boolean;
  competitorProjects: boolean;
}

interface MapLayerSelectorProps {
  layers: MapLayerState;
  onChangeLayers: (next: MapLayerState) => void;
  infraCount: number;
  competitorProjectCount: number;
}

export const MapLayerSelector: React.FC<MapLayerSelectorProps> = ({
  layers,
  onChangeLayers,
  infraCount,
  competitorProjectCount,
}) => {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  const toggle = (key: keyof MapLayerState) => {
    onChangeLayers({ ...layers, [key]: !layers[key] });
  };

  const items: Array<{
    key: keyof MapLayerState;
    label: string;
    hint?: string;
    disabled?: boolean;
  }> = [
    { key: "monitoredLocations", label: "Monitored Locations" },
    { key: "nearbyHighlight", label: "Nearby Within Radius" },
    { key: "corridors", label: "OMR & ECR Corridors" },
    {
      key: "infrastructure",
      label: `Infrastructure (${infraCount})`,
      hint: infraCount === 0 ? "No verified coords" : "From Module 1",
    },
    {
      key: "competitorProjects",
      label: `Competitor Projects (${competitorProjectCount})`,
      hint: competitorProjectCount === 0 ? "No verified records" : "Verified DB",
      disabled: competitorProjectCount === 0,
    },
  ];

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label="Toggle map layers"
        title="Map layers"
        className={`inline-flex h-8 items-center gap-1 rounded-lg border px-2 text-xs font-medium transition ${
          open
            ? "border-[#B69A65] bg-[#174B37] text-white"
            : "border-lux-border bg-white text-[#174B37] hover:border-[#B69A65] hover:bg-lux-ivory"
        }`}
      >
        <Layers className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">Layers</span>
      </button>

      {open && (
        <div className="absolute right-0 top-9 z-[1200] w-60 rounded-xl border border-lux-border bg-white p-2.5 shadow-lg">
          <div className="mb-1.5 px-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
            Map Layers
          </div>
          <div className="space-y-1">
            {items.map((item) => (
              <label
                key={item.key}
                className={`flex items-center justify-between rounded-lg px-2 py-1.5 text-xs ${
                  item.disabled
                    ? "cursor-not-allowed opacity-55"
                    : "cursor-pointer hover:bg-lux-ivory"
                }`}
              >
                <span className="flex items-center gap-2 text-slate-800">
                  <input
                    type="checkbox"
                    checked={layers[item.key] && !item.disabled}
                    disabled={item.disabled}
                    onChange={() => toggle(item.key)}
                    className="h-3.5 w-3.5 rounded border-slate-300 accent-[#174B37]"
                  />
                  <span>{item.label}</span>
                </span>
                {item.hint && (
                  <span className="text-[9.5px] text-slate-400">{item.hint}</span>
                )}
              </label>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
