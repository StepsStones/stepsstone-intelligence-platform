"""Location intelligence service linking infrastructure projects to StepsStone target corridors."""

import math
import re
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.seed import normalize_location_name
from app.models.enums import (
    ChainageConsistencyStatus,
    ConfidenceLevel,
    GeographicImpactClassification,
    RelevanceType,
)
from app.models.infrastructure import InfrastructureProject, MonitoredLocation
from app.services.research.extraction_validator import ValidatedInfrastructureProject

# Approximate documented NH-32 (GST Road) chainage reference brackets (km from Kathipara/Chennai)
NH32_CORRIDOR_KM_BRACKETS: dict[str, tuple[float, float]] = {
    "tambaram": (26.0, 31.5),
    "vandalur": (31.5, 33.5),
    "urapakkam": (33.5, 36.0),
    "guduvanchery": (36.5, 40.5),
    "maraimalai nagar": (41.0, 44.8),
    "singaperumal koil": (46.5, 49.0),
    "chengalpattu": (53.5, 59.0),
}

# Domain knowledge graph of neighboring Chennai & suburban growth corridors.
# Notes explicitly indicate corridor-level associations rather than confirmed site proximity.
CORRIDOR_ADJACENCY: dict[str, list[tuple[str, str]]] = {
    "poonamallee": [
        ("kattupakkam", "Adjacent node along Mount-Poonamallee High Road corridor (unconfirmed project proximity)"),
        ("porur", "Eastern arterial & Metro Phase 2 corridor link (unconfirmed project proximity)"),
        ("sriperumbudur", "Western NH48 corridor continuation (unconfirmed project proximity)"),
    ],
    "kattupakkam": [
        ("poonamallee", "Western neighbour along Mount-Poonamallee High Road corridor (unconfirmed project proximity)"),
        ("porur", "Eastern junction along Arcot/Mount-Poonamallee corridor (unconfirmed project proximity)"),
    ],
    "porur": [
        ("kattupakkam", "Adjacent western residential corridor (unconfirmed project proximity)"),
        ("poonamallee", "Metro Phase 2 Corridor 4 linkage (unconfirmed project proximity)"),
    ],
    "sriperumbudur": [
        ("sunguvarchatram", "Western NH48 industrial extension corridor (unconfirmed project proximity)"),
        ("oragadam", "Oragadam-Sriperumbudur Industrial Corridor link (unconfirmed project proximity)"),
        ("poonamallee", "Eastern gateway toward Chennai via NH48 corridor (unconfirmed project proximity)"),
    ],
    "sunguvarchatram": [
        ("sriperumbudur", "Adjacent NH48 industrial & electronics corridor (unconfirmed project proximity)"),
        ("oragadam", "Southern industrial logistics corridor link (unconfirmed project proximity)"),
    ],
    "oragadam": [
        ("sriperumbudur", "Northern industrial corridor connection (unconfirmed project proximity)"),
        ("tambaram", "Eastern arterial connectivity via Oragadam-Tambaram corridor (unconfirmed project proximity)"),
        ("guduvanchery", "Nearby residential catchment via GST/Oragadam corridor (unconfirmed project proximity)"),
        ("maraimalai nagar", "Industrial/residential belt across GST Road corridor (unconfirmed project proximity)"),
    ],
    "tambaram": [
        ("guduvanchery", "Southern GST Road & suburban rail corridor (unconfirmed project proximity)"),
        ("oragadam", "Western industrial feeder corridor via Mudichur-Oragadam Rd (unconfirmed project proximity)"),
        ("omr", "Eastern link via Tambaram-Velachery / Medavakkam corridor (unconfirmed project proximity)"),
    ],
    "guduvanchery": [
        ("tambaram", "Northern suburban transit corridor (unconfirmed project proximity)"),
        ("maraimalai nagar", "Southern GST Road industrial corridor (unconfirmed project proximity)"),
        ("chengalpattu", "Southern NH32/suburban rail continuation (unconfirmed project proximity)"),
        ("oragadam", "Western industrial workforce residential catchment (unconfirmed project proximity)"),
    ],
    "maraimalai nagar": [
        ("guduvanchery", "Northern GST Road residential corridor (unconfirmed project proximity)"),
        ("chengalpattu", "Southern district headquarters corridor (unconfirmed project proximity)"),
        ("oragadam", "Cross-corridor industrial belt connection (unconfirmed project proximity)"),
    ],
    "chengalpattu": [
        ("maraimalai nagar", "Northern GST Road corridor (unconfirmed project proximity)"),
        ("guduvanchery", "Northern suburban commuter corridor (unconfirmed project proximity)"),
    ],
    "omr": [
        ("ecr", "Parallel coastal corridor linked via east-west connectors (unconfirmed project proximity)"),
        ("tambaram", "Western arterial link via Medavakkam-Sholinganallur corridor (unconfirmed project proximity)"),
    ],
    "ecr": [
        ("omr", "Parallel IT corridor connected by east-west link roads (unconfirmed project proximity)"),
    ],
}

# Location aliases/sub-nodes that map cleanly to monitored corridors
LOCATION_ALIASES: dict[str, list[str]] = {
    "omr": ["old mahabalipuram road", "sholinganallur", "siruseri", "navalur", "kelambakkam", "thoraipakkam", "perungudi", "padur"],
    "ecr": ["east coast road", "mahabalipuram", "kovalam", "neelankarai", "uthandi", "muttukadu"],
    "sriperumbudur": ["parandur", "irungattukottai"],
    "guduvanchery": ["kilambakkam", "urapakkam", "vandalur"],
    "tambaram": ["chromepet", "perungalathur", "mudichur"],
    "poonamallee": ["avadi", "thirumazhisai", "nazarethpettai"],
    "oragadam": ["vallam", "vadakkupattu"],
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in km between two verified WGS84 coordinates."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


@dataclass
class LocationMatch:
    """Resolved link between an infrastructure project and a monitored StepsStone location."""

    location_id: int
    location_name: str
    corridor: Optional[str]
    relevance_type: str
    distance_note: Optional[str]
    impact_summary: str
    impact_classification: str = GeographicImpactClassification.DIRECT_SCOPE.value
    evidence_basis: Optional[str] = None
    coordinates_verified: bool = False
    chainage_range: Optional[str] = None
    chainage_consistency_status: str = ChainageConsistencyStatus.UNVERIFIED.value
    chainage_notes: Optional[str] = None
    geographic_confidence: str = ConfidenceLevel.MEDIUM.value
    validation_rules_applied: list[str] | None = None


@dataclass
class ChainageValidationResult:
    """Extracted highway/corridor chainage span and consistency findings."""

    chainage_range: Optional[str]
    km_bounds: Optional[tuple[float, float]]
    consistency_status: str
    notes: Optional[str]
    flagged_locations: set[str]


def _contains_location_token(text: str, token: str) -> bool:
    """Match a location or alias using word boundaries so 'porur' never matches 'thiruporur'."""
    if not text or not token:
        return False
    clean_tok = " ".join(token.lower().split())
    pattern = rf"(?<![a-z0-9]){re.escape(clean_tok)}(?![a-z0-9])"
    return re.search(pattern, text) is not None


def extract_chainage_validation(
    text: str,
    named_norms: set[str],
    tender_texts: Optional[list[str]] = None,
) -> ChainageValidationResult:
    """Extract Km A–Km B bounds and detect mismatches against known NH-32 corridor geometry."""
    combined = " ".join([text, *(tender_texts or [])]).lower()
    span_match = re.search(
        r"\bkm\s*(\d+(?:\.\d+)?)\s*(?:to|and|-|–)\s*(?:km\s*)?(\d+(?:\.\d+)?)\b",
        combined,
        re.I,
    )
    single_kms = [float(x) for x in re.findall(r"\bkm\s*(\d+(?:\.\d+)?)\b", combined, re.I)]

    if span_match:
        low_km = float(span_match.group(1))
        high_km = float(span_match.group(2))
        if low_km > high_km:
            low_km, high_km = high_km, low_km
        ch_range = f"Km {low_km:.3f} to Km {high_km:.3f}"
        bounds: Optional[tuple[float, float]] = (low_km, high_km)
    elif len(single_kms) >= 2:
        low_km, high_km = min(single_kms), max(single_kms)
        ch_range = f"Km {low_km:.3f} to Km {high_km:.3f}"
        bounds = (low_km, high_km)
    elif len(single_kms) == 1:
        ch_range = f"Km {single_kms[0]:.3f}"
        bounds = (single_kms[0], single_kms[0])
    else:
        return ChainageValidationResult(
            chainage_range=None,
            km_bounds=None,
            consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
            notes="No explicit highway/rail chainage coordinates or Km bounds recorded in stored sources.",
            flagged_locations=set(),
        )

    # Apply NH-32 section check only when corridor appears to be NH-32 / NH-45 / GST Road
    is_nh32 = any(
        tok in combined for tok in ("nh-32", "nh 32", "nh-45", "nh 45", "gst road", "tambaram", "chengalpattu")
    )
    if not is_nh32:
        return ChainageValidationResult(
            chainage_range=ch_range,
            km_bounds=bounds,
            consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
            notes=f"Chainage recorded ({ch_range}); corridor Km benchmark table not calibrated for this route.",
            flagged_locations=set(),
        )

    low_km, high_km = bounds
    flagged: set[str] = set()
    mismatch_msgs: list[str] = []
    for loc_norm in sorted(named_norms):
        if loc_norm in NH32_CORRIDOR_KM_BRACKETS:
            b_low, b_high = NH32_CORRIDOR_KM_BRACKETS[loc_norm]
            # Overlap test with +/- 0.5 km tolerance
            overlaps = (high_km + 0.5) >= b_low and (low_km - 0.5) <= b_high
            if not overlaps:
                flagged.add(loc_norm)
                mismatch_msgs.append(
                    f"Named node '{loc_norm}' (typical NH-32 ~Km {b_low:.1f}-{b_high:.1f}) falls outside {ch_range}"
                )
            elif loc_norm == "maraimalai nagar" and high_km < b_high - 0.5:
                flagged.add(loc_norm)
                mismatch_msgs.append(
                    f"Upper bound {ch_range} ends at edge of Maraimalai Nagar (~Km {b_low:.1f}-{b_high:.1f}); exact pier chainage requires RFP drawings"
                )

    if flagged:
        return ChainageValidationResult(
            chainage_range=ch_range,
            km_bounds=bounds,
            consistency_status=ChainageConsistencyStatus.MISMATCH_FLAGGED.value,
            notes="; ".join(mismatch_msgs) + ".",
            flagged_locations=flagged,
        )

    return ChainageValidationResult(
        chainage_range=ch_range,
        km_bounds=bounds,
        consistency_status=ChainageConsistencyStatus.CONSISTENT.value,
        notes=f"Named corridor nodes fall within or near {ch_range} (official pier coordinates remain unverified unless separately cited).",
        flagged_locations=set(),
    )


@dataclass
class GeographicEvaluationResult:
    """Complete 12-corridor evaluation separating affected mappings from unrelated locations."""

    mapped_matches: list[LocationMatch]
    all_12_classifications: list[LocationMatch]


def _strip_negated_locations(text: str) -> str:
    """Remove negated clauses like 'not in Sunguvarchatram' before location matching."""
    return re.sub(
        r"\b(?:not\s+in|outside|excluding|other\s+than)\s+[a-z0-9\s-]{2,40}",
        " ",
        text.lower(),
    )


def _project_searchable_text(project: ValidatedInfrastructureProject | InfrastructureProject) -> str:
    """Site/corridor text excluding `project.district` so broad county matches never imply direct site proximity."""
    parts = [
        project.project_name,
        project.description or "",
        project.primary_location or "",
        " ".join(project.nearby_growth_corridors or []),
        project.connectivity_benefits or "",
    ]
    return _strip_negated_locations(" ".join(parts))


def analyze_project_locations(
    db: Session,
    project: ValidatedInfrastructureProject,
) -> list[LocationMatch]:
    """Identify direct, alias, and nearby StepsStone monitored locations affected by a project."""
    return evaluate_project_geography(db, project=project).mapped_matches


def evaluate_project_geography(
    db: Session,
    *,
    project: ValidatedInfrastructureProject | InfrastructureProject,
    location_evidence: Optional[list[dict[str, Optional[str]]]] = None,
    tender_texts: Optional[list[str]] = None,
) -> GeographicEvaluationResult:
    """Classify all 12 monitored locations across the 5 StepsStone geographic impact tiers."""
    active_locations = list(
        db.scalars(
            select(MonitoredLocation)
            .where(MonitoredLocation.is_active.is_(True))
            .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
        ).all()
    )
    loc_by_norm = {loc.normalized_name: loc for loc in active_locations}
    searchable_text = _project_searchable_text(project)
    primary_norm = normalize_location_name(_strip_negated_locations(project.primary_location or ""))
    district_text = _strip_negated_locations(project.district or "")

    evidence_by_norm: dict[str, dict[str, Optional[str]]] = {}
    for ev in location_evidence or []:
        loc_key = normalize_location_name(ev.get("location_name") or "")
        if loc_key:
            evidence_by_norm[loc_key] = ev

    named_for_chainage: set[str] = set()
    for loc in active_locations:
        if _contains_location_token(searchable_text, loc.normalized_name):
            named_for_chainage.add(loc.normalized_name)
    chainage_res = extract_chainage_validation(searchable_text, named_for_chainage, tender_texts=tender_texts)

    matches: dict[int, LocationMatch] = {}

    # 1. Direct Scope & Indirect Corridor Association (word-boundary matches + verified route evidence)
    for loc in active_locations:
        norm = loc.normalized_name
        coords_ok = loc.latitude is not None and loc.longitude is not None
        is_primary = bool(
            primary_norm and (_contains_location_token(primary_norm, norm) or _contains_location_token(norm, primary_norm))
        )
        in_text = _contains_location_token(searchable_text, norm)
        in_district_only = (not is_primary) and (not in_text) and _contains_location_token(district_text, norm)
        matched_aliases = [
            alias for alias in LOCATION_ALIASES.get(norm, []) if _contains_location_token(searchable_text, alias)
        ]
        ev = evidence_by_norm.get(norm)
        proposed_cls = (ev.get("proposed_classification") or "").strip() if ev else ""
        ev_text = (ev.get("evidence_text") or "").strip() if ev else ""
        ev_coords_note = (ev.get("coordinates_note") or "").strip() if ev else ""

        rules_applied: list[str] = ["word_boundary_matching"]
        loc_chainage_status = chainage_res.consistency_status
        loc_chainage_notes = chainage_res.notes
        if norm in chainage_res.flagged_locations:
            loc_chainage_status = ChainageConsistencyStatus.MISMATCH_FLAGGED.value
            rules_applied.append("chainage_mismatch_flagged")

        if is_primary or in_text or (
            proposed_cls == GeographicImpactClassification.DIRECT_SCOPE.value and ev_text
        ):
            if chainage_res.km_bounds and norm not in chainage_res.flagged_locations:
                rules_applied.append("chainage_consistent")
            basis = (
                ev_text
                or (
                    f"Primary project location '{project.primary_location}' directly references {loc.name}."
                    if is_primary
                    else f"Verified project scope explicitly names {loc.name}."
                )
            )
            coords_flag = bool(coords_ok and ev_coords_note)
            if not coords_flag:
                rules_applied.append("no_verified_project_coordinates")
            geo_conf = (
                ConfidenceLevel.LOW.value
                if loc_chainage_status == ChainageConsistencyStatus.MISMATCH_FLAGGED.value
                else ConfidenceLevel.HIGH.value
                if coords_flag
                else ConfidenceLevel.MEDIUM.value
            )
            matches[loc.id] = LocationMatch(
                location_id=loc.id,
                location_name=loc.name,
                corridor=loc.corridor,
                relevance_type=RelevanceType.DIRECT.value,
                distance_note=f"Directly references {loc.name}" if is_primary else f"Mentioned in project scope ({loc.name})",
                impact_summary=(
                    f"Project scope references {loc.name}"
                    + (f" ({loc.corridor})" if loc.corridor else "")
                    + ". Corridor association does not by itself prove plot entitlement or price appreciation."
                ),
                impact_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
                evidence_basis=basis,
                coordinates_verified=coords_flag,
                chainage_range=chainage_res.chainage_range,
                chainage_consistency_status=loc_chainage_status,
                chainage_notes=loc_chainage_notes,
                geographic_confidence=geo_conf,
                validation_rules_applied=rules_applied,
            )
        elif in_district_only:
            # Rule: A broad district match NEVER proves direct town/site proximity
            rules_applied.append("broad_district_match_downgraded")
            matches[loc.id] = LocationMatch(
                location_id=loc.id,
                location_name=loc.name,
                corridor=loc.corridor,
                relevance_type=RelevanceType.NEARBY.value,
                distance_note=f"Broad district match ('{project.district}') only — proximity unconfirmed",
                impact_summary=(
                    f"Project lies within {project.district} district; site-level direct impact on "
                    f"{loc.name} is NOT established from district name alone."
                ),
                impact_classification=GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
                evidence_basis=f"Matched only on broad district attribute '{project.district}'; site-level alignment evidence missing.",
                coordinates_verified=False,
                chainage_range=chainage_res.chainage_range,
                chainage_consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
                chainage_notes="District-level match lacks site coordinates or town chainage alignment.",
                geographic_confidence=ConfidenceLevel.LOW.value,
                validation_rules_applied=rules_applied,
            )
        elif matched_aliases or (
            proposed_cls == GeographicImpactClassification.INDIRECT_CORRIDOR.value and ev_text
        ):
            rules_applied.append("corridor_alias_association")
            alias_label = ", ".join(matched_aliases[:3])
            basis = ev_text or f"Project scope references corridor node(s): {alias_label} linked to {loc.name}."
            matches[loc.id] = LocationMatch(
                location_id=loc.id,
                location_name=loc.name,
                corridor=loc.corridor,
                relevance_type=RelevanceType.CORRIDOR.value,
                distance_note=f"Corridor-level association with {loc.name} (not confirmed site proximity)",
                impact_summary=(
                    f"Project affects nodes along the {loc.name} influence corridor; "
                    "corridor association does not prove direct property benefit or last-mile access."
                ),
                impact_classification=GeographicImpactClassification.INDIRECT_CORRIDOR.value,
                evidence_basis=basis,
                coordinates_verified=False,
                chainage_range=chainage_res.chainage_range,
                chainage_consistency_status=loc_chainage_status,
                chainage_notes=loc_chainage_notes,
                geographic_confidence=ConfidenceLevel.LOW.value,
                validation_rules_applied=rules_applied,
            )
        elif proposed_cls == GeographicImpactClassification.NEARBY_CONFIRMED.value and ev_text:
            rules_applied.append("confirmed_nearby_evidence")
            matches[loc.id] = LocationMatch(
                location_id=loc.id,
                location_name=loc.name,
                corridor=loc.corridor,
                relevance_type=RelevanceType.NEARBY.value,
                distance_note=ev_coords_note or f"Confirmed proximity near {loc.name}",
                impact_summary=ev_text,
                impact_classification=GeographicImpactClassification.NEARBY_CONFIRMED.value,
                evidence_basis=ev_text,
                coordinates_verified=bool(coords_ok and ev_coords_note),
                chainage_range=chainage_res.chainage_range,
                chainage_consistency_status=loc_chainage_status,
                chainage_notes=loc_chainage_notes,
                geographic_confidence=ConfidenceLevel.HIGH.value if coords_ok else ConfidenceLevel.MEDIUM.value,
                validation_rules_applied=rules_applied,
            )
        elif proposed_cls == GeographicImpactClassification.NEARBY_UNCONFIRMED.value and ev_text:
            rules_applied.append("unconfirmed_nearby_report")
            matches[loc.id] = LocationMatch(
                location_id=loc.id,
                location_name=loc.name,
                corridor=loc.corridor,
                relevance_type=RelevanceType.NEARBY.value,
                distance_note=f"Nearby association reported for {loc.name} (proximity unconfirmed)",
                impact_summary=ev_text,
                impact_classification=GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
                evidence_basis=ev_text,
                coordinates_verified=False,
                chainage_range=chainage_res.chainage_range,
                chainage_consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
                chainage_notes=loc_chainage_notes,
                geographic_confidence=ConfidenceLevel.LOW.value,
                validation_rules_applied=rules_applied,
            )

    # 2. Nearby – Unconfirmed corridor adjacency expansion based on Direct Scope matches
    direct_norms = [
        loc_by_norm[m_norm].normalized_name
        for m_norm in loc_by_norm
        if loc_by_norm[m_norm].id in matches
        and matches[loc_by_norm[m_norm].id].relevance_type == RelevanceType.DIRECT.value
    ]
    for d_norm in direct_norms:
        for neighbor_norm, note in CORRIDOR_ADJACENCY.get(d_norm, []):
            neighbor = loc_by_norm.get(neighbor_norm)
            if neighbor and neighbor.id not in matches:
                source_name = loc_by_norm[d_norm].name
                matches[neighbor.id] = LocationMatch(
                    location_id=neighbor.id,
                    location_name=neighbor.name,
                    corridor=neighbor.corridor,
                    relevance_type=RelevanceType.NEARBY.value,
                    distance_note=note,
                    impact_summary=(
                        f"Indirect corridor association via {source_name} (not confirmed geographic proximity). "
                        "Corridor association does not prove direct property benefit."
                    ),
                    impact_classification=GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
                    evidence_basis=(
                        f"Corridor adjacency via Direct Scope location {source_name}; "
                        "site-level distance/interchange proximity is unconfirmed."
                    ),
                    coordinates_verified=False,
                    chainage_range=chainage_res.chainage_range,
                    chainage_consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
                    chainage_notes="Adjacency inferred from corridor topology only; not site-confirmed.",
                    geographic_confidence=ConfidenceLevel.LOW.value,
                    validation_rules_applied=["corridor_adjacency_unconfirmed"],
                )

    # 3. Classify remaining corridors explicitly as No Established Relationship
    all_12: list[LocationMatch] = []
    for loc in active_locations:
        if loc.id in matches:
            all_12.append(matches[loc.id])
        else:
            ev = evidence_by_norm.get(loc.normalized_name)
            ev_text = (ev.get("evidence_text") or "").strip() if ev else ""
            all_12.append(
                LocationMatch(
                    location_id=loc.id,
                    location_name=loc.name,
                    corridor=loc.corridor,
                    relevance_type=RelevanceType.NEARBY.value,
                    distance_note="No direct, corridor, or proximity linkage established.",
                    impact_summary=f"No established project relationship found for {loc.name}.",
                    impact_classification=GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value,
                    evidence_basis=ev_text
                    or f"Project record and Deep Research evidence do not establish a relationship with {loc.name}.",
                    coordinates_verified=False,
                    chainage_range=None,
                    chainage_consistency_status=ChainageConsistencyStatus.UNVERIFIED.value,
                    chainage_notes=None,
                    geographic_confidence=ConfidenceLevel.HIGH.value,
                    validation_rules_applied=["no_linkage_established"],
                )
            )

    return GeographicEvaluationResult(
        mapped_matches=list(matches.values()),
        all_12_classifications=all_12,
    )
