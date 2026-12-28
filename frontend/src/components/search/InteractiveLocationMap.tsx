import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  Circle,
  MapContainer,
  Marker,
  Polyline,
  TileLayer,
  Tooltip,
  useMap,
} from "react-leaflet";
import {
  AlertTriangle,
  ChevronDown,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
} from "lucide-react";
import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";
import {
  computeNearbyLocations,
  ECR_CORRIDOR_PATH,
  OMR_CORRIDOR_PATH,
  resolveLocationCoords,
} from "./locationGeoUtils";
import { MapLayerSelector, type MapLayerState } from "./MapLayerSelector";
import { MapLegend } from "./MapLegend";
import { RadiusSelector } from "./RadiusSelector";

export interface InfrastructureMarkerItem {
  id: number;
  project_name: string;
  category?: string;
  status?: string;
  latitude?: number | null;
  longitude?: number | null;
}

interface InteractiveLocationMapProps {
  locations: SearchLocationSummaryRead[];
  selectedLocationId: number | null;
  radiusKm: number;
  onChangeRadius: (radiusKm: number) => void;
  onSelectLocation: (locationId: number) => void;
  infrastructureProjects?: InfrastructureMarkerItem[];
  competitorProjectCount?: number;
}

const OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors';

function createMarkerIcon(
  isSelected: boolean,
  isWithinRadius: boolean,
  isCorridor: boolean
): L.DivIcon {
  const classes = [
    "ss-marker-dot",
    isSelected ? "is-selected" : "",
    !isSelected && !isWithinRadius ? "is-outside" : "",
    isCorridor ? "is-corridor" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return L.divIcon({
    className: "ss-leaflet-div-icon",
    html: `<div class="ss-marker-wrapper">
      ${isSelected ? '<span class="ss-marker-pulse"></span>' : ""}
      <span class="${classes}"></span>
    </div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
}

function createInfraIcon(): L.DivIcon {
  return L.divIcon({
    className: "ss-leaflet-div-icon",
    html: `<div style="width:12px;height:12px;background:#0284c7;border:2px solid #fff;transform:rotate(45deg);box-shadow:0 2px 5px rgba(2,132,199,0.45);"></div>`,
    iconSize: [12, 12],
    iconAnchor: [6, 6],
  });
}

interface MapControllerProps {
  allBounds: L.LatLngBounds;
  selectedLatLng: [number, number] | null;
  radiusKm: number;
  selectedId: number | null;
  resetTrigger: number;
  isFullscreen: boolean;
  mapRef: React.MutableRefObject<L.Map | null>;
}

const MapController: React.FC<MapControllerProps> = ({
  allBounds,
  selectedLatLng,
  radiusKm,
  selectedId,
  resetTrigger,
  isFullscreen,
  mapRef,
}) => {
  const map = useMap();
  const initialDone = useRef(false);

  useEffect(() => {
    mapRef.current = map;
    return () => {
      mapRef.current = null;
    };
  }, [map, mapRef]);

  // Fit radius circle cleanly around selected location whenever location or radius changes
  useEffect(() => {
    if (selectedLatLng && radiusKm > 0) {
      const circleBounds = L.latLng(selectedLatLng[0], selectedLatLng[1]).toBounds(
        radiusKm * 2000 // diameter in meters
      );
      if (!initialDone.current) {
        map.fitBounds(circleBounds, { padding: [32, 32], maxZoom: 14 });
        initialDone.current = true;
      } else {
        map.flyToBounds(circleBounds, {
          padding: [36, 36],
          maxZoom: 14,
          duration: 0.65,
        });
      }
    } else if (!initialDone.current && allBounds.isValid()) {
      map.fitBounds(allBounds, { padding: [36, 36], maxZoom: 12 });
      initialDone.current = true;
    }
  }, [map, selectedId, selectedLatLng, radiusKm, allBounds]);

  // Reset view back to all 12 monitored locations
  useEffect(() => {
    if (resetTrigger > 0 && allBounds.isValid()) {
      map.flyToBounds(allBounds, { padding: [36, 36], maxZoom: 12, duration: 0.7 });
    }
  }, [map, allBounds, resetTrigger]);

  // Auto invalidateSize when sidebar or container resizes
  useEffect(() => {
    const container = map.getContainer();
    if (typeof ResizeObserver === "undefined") {
      const t = setTimeout(() => map.invalidateSize(), 150);
      return () => clearTimeout(t);
    }
    const observer = new ResizeObserver(() => map.invalidateSize({ animate: false }));
    observer.observe(container);
    return () => observer.disconnect();
  }, [map]);

  useEffect(() => {
    const timer = setTimeout(() => map.invalidateSize(), 150);
    return () => clearTimeout(timer);
  }, [map, isFullscreen]);

  return null;
};

export const InteractiveLocationMap: React.FC<InteractiveLocationMapProps> = ({
  locations,
  selectedLocationId,
  radiusKm,
  onChangeRadius,
  onSelectLocation,
  infrastructureProjects = [],
  competitorProjectCount = 0,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const dropdownRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);

  const [resetTrigger, setResetTrigger] = useState(0);
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [tileRetryKey, setTileRetryKey] = useState(0);
  const [tilesFailed, setTilesFailed] = useState(false);
  const tileErrorCountRef = useRef(0);

  const [layers, setLayers] = useState<MapLayerState>({
    monitoredLocations: true,
    nearbyHighlight: true,
    corridors: true,
    infrastructure: false,
    competitorProjects: false,
  });

  const nearbyItems = useMemo(
    () => computeNearbyLocations(locations, selectedLocationId, radiusKm),
    [locations, selectedLocationId, radiusKm]
  );

  const selectedItem = useMemo(
    () => nearbyItems.find((i) => i.isSelected) ?? null,
    [nearbyItems]
  );

  const selectedLatLng = useMemo<[number, number] | null>(
    () =>
      selectedItem ? [selectedItem.coord.lat, selectedItem.coord.lng] : null,
    [selectedItem]
  );

  const allBounds = useMemo(() => {
    const pts: [number, number][] = [
      ...nearbyItems.map((i) => [i.coord.lat, i.coord.lng] as [number, number]),
      ...OMR_CORRIDOR_PATH,
      ...ECR_CORRIDOR_PATH,
    ];
    return L.latLngBounds(
      pts.length > 0 ? pts : [[12.68, 79.88], [13.08, 80.28]]
    );
  }, [nearbyItems]);

  const geocodedInfra = useMemo(
    () =>
      infrastructureProjects.filter(
        (p) =>
          typeof p.latitude === "number" &&
          typeof p.longitude === "number" &&
          Number.isFinite(p.latitude) &&
          Number.isFinite(p.longitude)
      ),
    [infrastructureProjects]
  );

  const filteredDropdownLocs = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return locations;
    return locations.filter((l) => {
      const meta = resolveLocationCoords(l);
      return (
        l.location_name.toLowerCase().includes(q) ||
        (meta?.zone.toLowerCase().includes(q) ?? false)
      );
    });
  }, [locations, search]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFsChange);
    return () => document.removeEventListener("fullscreenchange", onFsChange);
  }, []);

  const toggleFullscreen = useCallback(async () => {
    if (!containerRef.current) return;
    try {
      if (!document.fullscreenElement) {
        if (containerRef.current.requestFullscreen) {
          await containerRef.current.requestFullscreen();
        } else {
          setIsFullscreen(true);
        }
      } else {
        await document.exitFullscreen();
      }
    } catch {
      setIsFullscreen((v) => !v);
    }
  }, []);

  const handleTileError = useCallback(() => {
    tileErrorCountRef.current += 1;
    if (tileErrorCountRef.current >= 4) {
      setTilesFailed(true);
    }
  }, []);

  const handleTileLoad = useCallback(() => {
    if (tilesFailed) setTilesFailed(false);
    tileErrorCountRef.current = 0;
  }, [tilesFailed]);

  const retryTiles = useCallback(() => {
    tileErrorCountRef.current = 0;
    setTilesFailed(false);
    setTileRetryKey((k) => k + 1);
  }, []);

  const handlePickLocation = (locId: number) => {
    onSelectLocation(locId);
    setDropdownOpen(false);
    setSearch("");
  };

  const omrLoc = locations.find((l) => l.location_name === "OMR");
  const ecrLoc = locations.find((l) => l.location_name === "ECR");

  return (
    <div
      ref={containerRef}
      className={`flex flex-col overflow-hidden rounded-2xl border border-lux-border bg-white shadow-sm ${
        isFullscreen ? "fixed inset-0 z-50 h-screen w-screen rounded-none" : "h-full"
      }`}
    >
      {/* Floating-Style Compact Toolbar */}
      <div className="space-y-2.5 border-b border-lux-border bg-white px-3.5 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div ref={dropdownRef} className="relative min-w-[175px] flex-1">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={search}
                onFocus={() => setDropdownOpen(true)}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setDropdownOpen(true);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && filteredDropdownLocs.length > 0) {
                    handlePickLocation(filteredDropdownLocs[0].location_id);
                  } else if (e.key === "Escape") {
                    setDropdownOpen(false);
                  }
                }}
                placeholder={
                  selectedItem
                    ? `Search location (${selectedItem.location.location_name})...`
                    : "Search Chennai location..."
                }
                aria-label="Search Chennai location"
                className="h-8 w-full rounded-lg border border-lux-border bg-lux-ivory/60 pl-8 pr-7 text-xs text-[#242424] placeholder:text-slate-400 focus:border-[#B69A65] focus:bg-white focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setDropdownOpen((o) => !o)}
                aria-label="Toggle location dropdown"
                className="absolute right-1.5 top-1.5 rounded p-0.5 text-slate-400 hover:text-[#174B37]"
              >
                <ChevronDown className="h-3.5 w-3.5" />
              </button>
            </div>

            {dropdownOpen && (
              <div className="absolute left-0 right-0 top-9 z-[1200] max-h-60 overflow-y-auto rounded-xl border border-lux-border bg-white py-1 shadow-lg">
                {filteredDropdownLocs.length === 0 ? (
                  <div className="px-3 py-2 text-xs text-slate-500">No matching locations.</div>
                ) : (
                  filteredDropdownLocs.map((loc) => {
                    const meta = resolveLocationCoords(loc);
                    const isSel = loc.location_id === selectedLocationId;
                    return (
                      <button
                        key={loc.location_id}
                        type="button"
                        onClick={() => handlePickLocation(loc.location_id)}
                        className={`flex w-full items-center justify-between px-3 py-1.5 text-left text-xs transition ${
                          isSel
                            ? "bg-[#174B37]/10 font-semibold text-[#174B37]"
                            : "text-[#242424] hover:bg-lux-ivory"
                        }`}
                      >
                        <div>
                          <span>{loc.location_name}</span>
                          {meta?.isCorridor && (
                            <span className="ml-1.5 rounded bg-[#B69A65]/20 px-1.5 py-0.5 text-[9px] font-semibold text-[#493629]">
                              Corridor
                            </span>
                          )}
                        </div>
                        <span className="text-[10px] text-slate-400">
                          {loc.tracked_keyword_count} kw
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-1">
            <MapLayerSelector
              layers={layers}
              onChangeLayers={setLayers}
              infraCount={geocodedInfra.length}
              competitorProjectCount={competitorProjectCount}
            />
            <button
              type="button"
              onClick={() => mapRef.current?.zoomIn()}
              title="Zoom in"
              aria-label="Zoom in"
              className="rounded-lg border border-lux-border bg-white p-1.5 text-[#174B37] transition hover:border-[#B69A65] hover:bg-lux-ivory"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => mapRef.current?.zoomOut()}
              title="Zoom out"
              aria-label="Zoom out"
              className="rounded-lg border border-lux-border bg-white p-1.5 text-[#174B37] transition hover:border-[#B69A65] hover:bg-lux-ivory"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setResetTrigger((n) => n + 1)}
              title="Fit all 12 monitored locations"
              aria-label="Reset map view"
              className="rounded-lg border border-lux-border bg-white p-1.5 text-[#174B37] transition hover:border-[#B69A65] hover:bg-lux-ivory"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={toggleFullscreen}
              title={isFullscreen ? "Exit fullscreen" : "Fullscreen map"}
              aria-label={isFullscreen ? "Exit fullscreen" : "Enter fullscreen"}
              className="rounded-lg border border-lux-border bg-white p-1.5 text-[#174B37] transition hover:border-[#B69A65] hover:bg-lux-ivory"
            >
              {isFullscreen ? (
                <Minimize2 className="h-3.5 w-3.5" />
              ) : (
                <Maximize2 className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
        </div>

        {/* Radius Presets & Custom Slider */}
        <RadiusSelector radiusKm={radiusKm} onChangeRadius={onChangeRadius} compact />
      </div>

      {/* Real OpenStreetMap Container */}
      <div
        className={`relative w-full flex-1 ${
          isFullscreen ? "h-full" : "min-h-[430px] lg:min-h-[500px]"
        }`}
      >
        <MapContainer
          center={[12.89, 80.08]}
          zoom={10}
          minZoom={9}
          maxZoom={19}
          zoomControl={false}
          scrollWheelZoom
          className="ss-leaflet-container h-full w-full"
        >
          <TileLayer
            key={`osm-${tileRetryKey}`}
            url={OSM_TILE_URL}
            attribution={OSM_ATTRIBUTION}
            maxZoom={19}
            eventHandlers={{
              tileerror: handleTileError,
              tileload: handleTileLoad,
            }}
          />

          <MapController
            allBounds={allBounds}
            selectedLatLng={selectedLatLng}
            radiusKm={radiusKm}
            selectedId={selectedLocationId}
            resetTrigger={resetTrigger}
            isFullscreen={isFullscreen}
            mapRef={mapRef}
          />

          {/* Selected Geographic Radius Circle */}
          {selectedLatLng && (
            <Circle
              center={selectedLatLng}
              radius={radiusKm * 1000}
              pathOptions={{
                color: "#174B37",
                weight: 2,
                dashArray: "7 6",
                fillColor: "#174B37",
                fillOpacity: 0.1,
              }}
            />
          )}

          {/* OMR & ECR Corridor Polylines */}
          {layers.corridors && (
            <>
              <Polyline
                positions={OMR_CORRIDOR_PATH}
                pathOptions={{
                  color:
                    omrLoc && selectedLocationId === omrLoc.location_id
                      ? "#B69A65"
                      : "#174B37",
                  weight: omrLoc && selectedLocationId === omrLoc.location_id ? 5 : 3.5,
                  opacity: 0.8,
                  lineCap: "round",
                }}
                eventHandlers={{
                  click: () => omrLoc && onSelectLocation(omrLoc.location_id),
                }}
              >
                <Tooltip sticky className="ss-map-popup-tooltip">
                  <div className="text-xs font-semibold text-[#174B37]">
                    OMR — IT Corridor
                  </div>
                  <div className="text-[10px] text-slate-500">
                    SH-49A · Madhya Kailash to Kelambakkam
                  </div>
                </Tooltip>
              </Polyline>

              <Polyline
                positions={ECR_CORRIDOR_PATH}
                pathOptions={{
                  color:
                    ecrLoc && selectedLocationId === ecrLoc.location_id
                      ? "#B69A65"
                      : "#2D6A4F",
                  weight: ecrLoc && selectedLocationId === ecrLoc.location_id ? 5 : 3,
                  opacity: 0.78,
                  dashArray: "6 5",
                  lineCap: "round",
                }}
                eventHandlers={{
                  click: () => ecrLoc && onSelectLocation(ecrLoc.location_id),
                }}
              >
                <Tooltip sticky className="ss-map-popup-tooltip">
                  <div className="text-xs font-semibold text-[#174B37]">
                    ECR — Coastal Corridor
                  </div>
                  <div className="text-[10px] text-slate-500">
                    SH-49 · Thiruvanmiyur to Kovalam
                  </div>
                </Tooltip>
              </Polyline>
            </>
          )}

          {/* Monitored Location Markers */}
          {layers.monitoredLocations &&
            nearbyItems.map(({ location, coord, distanceKm, isSelected, isWithinRadius }) => {
              const isHovered = hoveredId === location.location_id;
              const highlightInRadius = layers.nearbyHighlight ? isWithinRadius : true;

              return (
                <Marker
                  key={location.location_id}
                  position={[coord.lat, coord.lng]}
                  icon={createMarkerIcon(
                    isSelected,
                    highlightInRadius,
                    coord.isCorridor
                  )}
                  zIndexOffset={isSelected ? 1000 : isHovered ? 600 : isWithinRadius ? 300 : 100}
                  eventHandlers={{
                    click: () => onSelectLocation(location.location_id),
                    mouseover: () => setHoveredId(location.location_id),
                    mouseout: () => setHoveredId(null),
                  }}
                >
                  {/* Permanent label ONLY for the selected location */}
                  {isSelected && !isHovered && (
                    <Tooltip
                      permanent
                      direction={coord.labelDirection}
                      offset={coord.labelOffset}
                      className="ss-map-label ss-map-label-selected"
                    >
                      {location.location_name}
                    </Tooltip>
                  )}

                  {/* Rich hover tooltip with distance */}
                  {isHovered && (
                    <Tooltip
                      direction="top"
                      offset={[0, -12]}
                      className="ss-map-popup-tooltip"
                    >
                      <div className="text-xs font-bold text-[#174B37]">
                        {location.location_name}
                      </div>
                      <div className="text-[10px] text-slate-500">{coord.zone}</div>
                      <div className="mt-1 space-y-0.5 border-t border-slate-100 pt-1 text-[10px] text-slate-700">
                        <div>{location.tracked_keyword_count} tracked searches</div>
                        {!isSelected && (
                          <div className="font-semibold text-[#174B37]">
                            {distanceKm.toFixed(1)} km from{" "}
                            {selectedItem?.location.location_name ?? "selected"}
                            {isWithinRadius ? " (in radius)" : " (outside)"}
                          </div>
                        )}
                      </div>
                    </Tooltip>
                  )}
                </Marker>
              );
            })}

          {/* Verified Infrastructure Markers (when layer enabled & coords exist) */}
          {layers.infrastructure &&
            geocodedInfra.map((proj) => (
              <Marker
                key={`infra-${proj.id}`}
                position={[proj.latitude as number, proj.longitude as number]}
                icon={createInfraIcon()}
                zIndexOffset={400}
              >
                <Tooltip direction="top" offset={[0, -8]} className="ss-map-popup-tooltip">
                  <div className="text-xs font-bold text-sky-800">{proj.project_name}</div>
                  <div className="text-[10px] text-slate-500">
                    {proj.category || "Infrastructure"} · {proj.status || "Tracked"}
                  </div>
                </Tooltip>
              </Marker>
            ))}
        </MapContainer>

        {/* Tile Error Banner with Retry */}
        {tilesFailed && (
          <div className="absolute inset-x-3 top-3 z-[1000] flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50/95 px-3.5 py-2.5 text-xs text-amber-950 shadow-md backdrop-blur">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
              <span>
                OpenStreetMap tiles could not load. Please check your connection or retry.
              </span>
            </div>
            <button
              type="button"
              onClick={retryTiles}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 shadow-sm transition hover:bg-amber-100"
            >
              <RefreshCw className="h-3 w-3" />
              Retry Map Tiles
            </button>
          </div>
        )}
      </div>

      {/* Compact Legend Footer */}
      <div className="border-t border-lux-border bg-white px-3.5 py-2">
        <MapLegend
          showInfra={layers.infrastructure && geocodedInfra.length > 0}
          radiusKm={radiusKm}
        />
      </div>
    </div>
  );
};
