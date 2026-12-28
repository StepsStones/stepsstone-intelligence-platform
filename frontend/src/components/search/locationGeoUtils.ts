import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";

export interface LocationCoordMeta {
  lat: number;
  lng: number;
  isCorridor: boolean;
  zone: string;
  labelDirection: "top" | "bottom" | "left" | "right";
  labelOffset: [number, number];
  coordSource: "database" | "verified_registry";
}

export const DEFAULT_RADIUS_KM = 5;
export const RADIUS_PRESETS_KM = [2, 5, 10, 15, 20] as const;

// Verified WGS84 coordinates (lat, lng) for the 12 monitored Chennai locations.
// Used when database latitude/longitude are null so future DB locations with
// coordinates automatically work without code changes.
export const VERIFIED_LOCATION_COORDS: Record<
  string,
  Omit<LocationCoordMeta, "coordSource">
> = {
  Poonamallee: {
    lat: 13.0473,
    lng: 80.0945,
    isCorridor: false,
    zone: "West (NH-48)",
    labelDirection: "top",
    labelOffset: [0, -10],
  },
  Kattupakkam: {
    lat: 13.0419,
    lng: 80.1235,
    isCorridor: false,
    zone: "Inner West",
    labelDirection: "bottom",
    labelOffset: [0, 10],
  },
  Porur: {
    lat: 13.0382,
    lng: 80.1565,
    isCorridor: false,
    zone: "Inner West Hub",
    labelDirection: "right",
    labelOffset: [10, 0],
  },
  Sriperumbudur: {
    lat: 12.9675,
    lng: 79.9419,
    isCorridor: false,
    zone: "West Industrial (NH-48)",
    labelDirection: "top",
    labelOffset: [0, -10],
  },
  Sunguvarchatram: {
    lat: 12.9277,
    lng: 79.8825,
    isCorridor: false,
    zone: "Far West Industrial (NH-48)",
    labelDirection: "right",
    labelOffset: [10, 0],
  },
  Oragadam: {
    lat: 12.8339,
    lng: 79.9516,
    isCorridor: false,
    zone: "South-West Industrial Belt",
    labelDirection: "right",
    labelOffset: [10, 0],
  },
  Tambaram: {
    lat: 12.9249,
    lng: 80.1,
    isCorridor: false,
    zone: "South Suburban (NH-32)",
    labelDirection: "left",
    labelOffset: [-10, 0],
  },
  Guduvanchery: {
    lat: 12.8453,
    lng: 80.0605,
    isCorridor: false,
    zone: "South Corridor (NH-32)",
    labelDirection: "left",
    labelOffset: [-10, 0],
  },
  "Maraimalai Nagar": {
    lat: 12.7927,
    lng: 80.0252,
    isCorridor: false,
    zone: "South Corridor (NH-32)",
    labelDirection: "right",
    labelOffset: [10, 0],
  },
  Chengalpattu: {
    lat: 12.6819,
    lng: 79.9888,
    isCorridor: false,
    zone: "South Growth Hub (NH-32)",
    labelDirection: "top",
    labelOffset: [0, -10],
  },
  OMR: {
    lat: 12.8996,
    lng: 80.2279,
    isCorridor: true,
    zone: "IT Corridor (SH-49A / Rajiv Gandhi Salai)",
    labelDirection: "left",
    labelOffset: [-12, 0],
  },
  ECR: {
    lat: 12.875,
    lng: 80.2515,
    isCorridor: true,
    zone: "Coastal Corridor (SH-49)",
    labelDirection: "right",
    labelOffset: [12, 0],
  },
};

// Verified corridor polylines: OMR (Madhya Kailash -> Kelambakkam) & ECR (Thiruvanmiyur -> Kovalam)
export const OMR_CORRIDOR_PATH: [number, number][] = [
  [13.0067, 80.249],
  [12.9815, 80.2465],
  [12.961, 80.2435],
  [12.9412, 80.2378],
  [12.8996, 80.2279],
  [12.8473, 80.2266],
  [12.8258, 80.2225],
  [12.7897, 80.2216],
];

export const ECR_CORRIDOR_PATH: [number, number][] = [
  [12.983, 80.2667],
  [12.9615, 80.2602],
  [12.948, 80.258],
  [12.9197, 80.2512],
  [12.875, 80.2515],
  [12.8058, 80.247],
  [12.789, 80.25],
];

/**
 * Resolve verified coordinates for any monitored location.
 * Prefers PostgreSQL latitude/longitude whenever populated so newly added
 * locations work automatically without frontend code edits.
 */
export function resolveLocationCoords(
  loc: SearchLocationSummaryRead
): LocationCoordMeta | null {
  const verified = VERIFIED_LOCATION_COORDS[loc.location_name];
  if (
    typeof loc.latitude === "number" &&
    typeof loc.longitude === "number" &&
    Number.isFinite(loc.latitude) &&
    Number.isFinite(loc.longitude)
  ) {
    return {
      lat: loc.latitude,
      lng: loc.longitude,
      isCorridor: verified?.isCorridor ?? /corridor|omr|ecr/i.test(loc.location_name),
      zone: verified?.zone ?? loc.corridor ?? loc.district ?? "Chennai Region",
      labelDirection: verified?.labelDirection ?? "top",
      labelOffset: verified?.labelOffset ?? [0, -10],
      coordSource: "database",
    };
  }
  if (verified) {
    return { ...verified, coordSource: "verified_registry" };
  }
  return null;
}

/**
 * Great-circle straight-line distance in kilometers between two WGS84 points.
 */
export function haversineDistanceKm(
  lat1: number,
  lng1: number,
  lat2: number,
  lng2: number
): number {
  const R = 6371; // Earth mean radius in km
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(toRad(lat1)) *
      Math.cos(toRad(lat2)) *
      Math.sin(dLng / 2) *
      Math.sin(dLng / 2);
  const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  return R * c;
}

/**
 * Area of a circular search radius in square kilometers.
 */
export function radiusCoverageAreaKm2(radiusKm: number): number {
  return Math.PI * radiusKm * radiusKm;
}

export interface NearbyLocationItem {
  location: SearchLocationSummaryRead;
  coord: LocationCoordMeta;
  distanceKm: number;
  isSelected: boolean;
  isWithinRadius: boolean;
}

export function computeNearbyLocations(
  locations: SearchLocationSummaryRead[],
  selectedLocationId: number | null,
  radiusKm: number
): NearbyLocationItem[] {
  const selected = locations.find((l) => l.location_id === selectedLocationId);
  const selectedCoord = selected ? resolveLocationCoords(selected) : null;

  return locations
    .map((location) => {
      const coord = resolveLocationCoords(location);
      if (!coord) return null;
      const isSelected = location.location_id === selectedLocationId;
      const distanceKm =
        selectedCoord && !isSelected
          ? haversineDistanceKm(
              selectedCoord.lat,
              selectedCoord.lng,
              coord.lat,
              coord.lng
            )
          : 0;
      const isWithinRadius = isSelected || (selectedCoord !== null && distanceKm <= radiusKm);
      return {
        location,
        coord,
        distanceKm,
        isSelected,
        isWithinRadius,
      };
    })
    .filter((item): item is NearbyLocationItem => item !== null)
    .sort((a, b) => {
      if (a.isSelected) return -1;
      if (b.isSelected) return 1;
      return a.distanceKm - b.distanceKm;
    });
}
