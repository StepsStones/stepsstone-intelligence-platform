import React, { useState } from "react";
import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";

interface CorridorSchematicMapProps {
  locations: SearchLocationSummaryRead[];
  selectedLocationId: number | null;
  onSelectLocation: (locationId: number) => void;
}

// Layout matched closely to the StepsStone reference image with clean non-overlapping gaps
const PILL_POSITIONS: Record<string, { x: number; y: number; width: number }> = {
  // West Corridor (NH-48)
  Sriperumbudur: { x: 186, y: 88, width: 126 },
  Poonamallee: { x: 328, y: 80, width: 118 },
  Sunguvarchatram: { x: 118, y: 118, width: 140 },

  // Inner West (clean spacing between Kattupakkam & Porur — zero overlap)
  Kattupakkam: { x: 344, y: 124, width: 116 },
  Porur: { x: 446, y: 124, width: 76 },

  // South-West & South Corridor (NH-32)
  Oragadam: { x: 204, y: 186, width: 102 },
  Tambaram: { x: 394, y: 170, width: 102 },
  Guduvanchery: { x: 356, y: 222, width: 124 },
  "Maraimalai Nagar": { x: 306, y: 266, width: 140 },
  Chengalpattu: { x: 266, y: 312, width: 122 },

  // East IT & Coastal Corridors
  OMR: { x: 540, y: 158, width: 82 },
  ECR: { x: 604, y: 206, width: 76 },
};

const CITY_CORE = { x: 500, y: 80 };

type StatusStyle = {
  key: "rising" | "stable" | "declining" | "insufficient";
  label: string;
  bg: string;
  border: string;
  text: string;
  dot: string;
};

function getLocationStatus(loc: SearchLocationSummaryRead): StatusStyle {
  if (loc.mean_monthly_searches === null || loc.metric_record_count === 0) {
    return {
      key: "insufficient",
      label: "Insufficient Data",
      bg: "#F8FAFC",
      border: "#CBD5E1",
      text: "#475569",
      dot: "#CBD5E1",
    };
  }
  const dir = (loc.trend_direction || "").toLowerCase();
  if (dir === "rising") {
    return {
      key: "rising",
      label: "Rising Search Interest",
      bg: "#ECFDF5",
      border: "#A7F3D0",
      text: "#065F46",
      dot: "#10B981",
    };
  }
  if (dir === "declining") {
    return {
      key: "declining",
      label: "Declining Search Interest",
      bg: "#FEF2F2",
      border: "#FECACA",
      text: "#991B1B",
      dot: "#EF4444",
    };
  }
  if (dir === "stable" || dir === "steady") {
    return {
      key: "stable",
      label: "Stable Search Interest",
      bg: "#F0F9FF",
      border: "#BAE6FD",
      text: "#0C4A6E",
      dot: "#0EA5E9",
    };
  }
  return {
    key: "insufficient",
    label: "Insufficient Data",
    bg: "#F8FAFC",
    border: "#CBD5E1",
    text: "#475569",
    dot: "#CBD5E1",
  };
}

export const CorridorSchematicMap: React.FC<CorridorSchematicMapProps> = ({
  locations,
  selectedLocationId,
  onSelectLocation,
}) => {
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  const hoveredLoc = locations.find((l) => l.location_id === hoveredId) ?? null;

  return (
    <div className="flex flex-col">
      {/* Clean Minimalist Map Card matching reference image */}
      <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <svg
          viewBox="0 0 680 355"
          className="h-auto w-full select-none"
          role="img"
          aria-label="Chennai monitored corridors schematic map"
        >
          {/* Subtle Bay of Bengal angled coastal band on the right */}
          <path d="M 565 0 L 680 0 L 680 355 L 518 355 Z" fill="#F2F7FA" />

          {/* Dashed Corridor Connection Lines */}
          <g
            fill="none"
            stroke="#DCE3EA"
            strokeWidth="3.5"
            strokeDasharray="8 8"
            strokeLinecap="round"
          >
            {/* West corridor: Core -> Poonamallee -> Sriperumbudur -> Sunguvarchatram */}
            <path d={`M ${CITY_CORE.x} ${CITY_CORE.y} L 328 80 L 186 88 L 118 118`} />
            {/* South corridor: Core -> Porur -> Tambaram -> Guduvanchery -> Maraimalai Nagar -> Chengalpattu */}
            <path d={`M ${CITY_CORE.x} ${CITY_CORE.y} L 446 124 L 394 170 L 356 222 L 306 266 L 266 312`} />
            {/* East IT corridor: Core -> OMR -> southeast */}
            <path d={`M ${CITY_CORE.x} ${CITY_CORE.y} L 540 158 L 594 236`} />
          </g>

          {/* Chennai City Core Indicator */}
          <g>
            <text
              x={CITY_CORE.x}
              y={CITY_CORE.y - 18}
              textAnchor="middle"
              fontSize="14.5"
              fontWeight="700"
              fill="#A0AEC0"
              letterSpacing="0.2"
            >
              Chennai City Core
            </text>
            <rect
              x={CITY_CORE.x - 19}
              y={CITY_CORE.y - 10}
              width="38"
              height="20"
              rx="10"
              fill="#D5DDE6"
            />
          </g>

          {/* 12 Clickable Rounded Pill-Shaped Location Labels */}
          {locations.map((loc) => {
            const pos = PILL_POSITIONS[loc.location_name];
            if (!pos) return null;

            const isSelected = loc.location_id === selectedLocationId;
            const isHovered = loc.location_id === hoveredId;
            const status = getLocationStatus(loc);
            const h = 30;
            const rx = 15;

            const fill = isSelected ? "#174B37" : status.bg;
            const stroke = isSelected
              ? "#B7D9C9"
              : isHovered
              ? "#174B37"
              : status.border;
            const strokeWidth = isSelected ? 3 : isHovered ? 1.5 : 1.25;
            const textFill = isSelected ? "#FFFFFF" : status.text;
            const dotFill = isSelected ? "#FFFFFF" : status.dot;

            return (
              <g
                key={loc.location_id}
                transform={`translate(${pos.x}, ${pos.y})`}
                className="cursor-pointer transition-transform duration-150"
                onClick={() => onSelectLocation(loc.location_id)}
                onMouseEnter={() => setHoveredId(loc.location_id)}
                onMouseLeave={() => setHoveredId(null)}
                role="button"
                tabIndex={0}
                aria-pressed={isSelected}
                aria-label={`${loc.location_name} — ${status.label}`}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectLocation(loc.location_id);
                  }
                }}
              >
                <rect
                  x={-pos.width / 2}
                  y={-h / 2}
                  width={pos.width}
                  height={h}
                  rx={rx}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={strokeWidth}
                  style={{
                    filter: isSelected
                      ? "drop-shadow(0 4px 10px rgba(23,75,55,0.22))"
                      : "drop-shadow(0 1px 2px rgba(15,23,42,0.05))",
                  }}
                />
                <circle
                  cx={-pos.width / 2 + 15}
                  cy={0}
                  r={5}
                  fill={dotFill}
                />
                <text
                  x={8}
                  y={4}
                  textAnchor="middle"
                  fontSize="12"
                  fontWeight={isSelected ? "700" : "600"}
                  fill={textFill}
                >
                  {loc.location_name}
                </text>
              </g>
            );
          })}
        </svg>

        {/* Subtle Hover Tooltip */}
        {hoveredLoc && (
          <div className="pointer-events-none absolute left-3 top-3 rounded-xl border border-slate-200 bg-white/95 px-3 py-2 text-xs shadow-md backdrop-blur">
            <div className="font-bold text-[#174B37]">{hoveredLoc.location_name}</div>
            <div className="text-[10.5px] text-slate-500">
              {getLocationStatus(hoveredLoc).label}
            </div>
            <div className="mt-0.5 text-[10.5px] text-slate-600">
              {hoveredLoc.tracked_keyword_count} tracked keywords
              {hoveredLoc.mean_monthly_searches != null
                ? ` · Avg ${Math.round(
                    Number(hoveredLoc.mean_monthly_searches)
                  ).toLocaleString()}/mo`
                : ""}
            </div>
          </div>
        )}
      </div>

      {/* Compact Legend Below the Map (no "Live" wording) */}
      <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 px-1 text-xs text-slate-600">
        <span className="inline-flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#CBD5E1]" />
          Insufficient Data
        </span>
        <span className="inline-flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#10B981]" />
          Rising Search Interest
        </span>
        <span className="inline-flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#0EA5E9]" />
          Stable Search Interest
        </span>
        <span className="inline-flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#EF4444]" />
          Declining Search Interest
        </span>
        <span className="inline-flex items-center gap-2">
          <span className="h-3 w-3 rounded-full bg-[#174B37] ring-2 ring-[#B7D9C9]" />
          Selected Location
        </span>
      </div>
    </div>
  );
};
