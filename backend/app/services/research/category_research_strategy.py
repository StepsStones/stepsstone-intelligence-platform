"""Category-adaptive research strategy and prompt builder for Dynamic Infrastructure Research."""

from dataclasses import dataclass
from typing import Optional

from app.models.enums import InfrastructureCategory
from app.models.infrastructure import InfrastructureProject, InfrastructureSource
from app.models.research_engine import ProjectEvidenceClaim


@dataclass(frozen=True)
class CategoryStrategy:
    """Authoritative domain, focus, and report-section guidance per infrastructure category."""

    category: str
    authoritative_organizations: tuple[str, ...]
    preferred_domains: tuple[str, ...]
    investigation_focus: tuple[str, ...]
    category_specific_sections: tuple[str, ...]


DEFAULT_STRATEGY = CategoryStrategy(
    category=InfrastructureCategory.OTHER.value,
    authoritative_organizations=("Government of Tamil Nadu", "CMDA", "PIB India"),
    preferred_domains=("tn.gov.in", "cmdachennai.gov.in", "pib.gov.in"),
    investigation_focus=(
        "official approvals and implementing agency",
        "tender status and contract awards",
        "project scope, alignment, and budget revisions",
        "construction progress, delays, and completion timeline",
    ),
    category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
)

CATEGORY_STRATEGIES: dict[str, CategoryStrategy] = {
    InfrastructureCategory.METRO_RAIL.value: CategoryStrategy(
        category=InfrastructureCategory.METRO_RAIL.value,
        authoritative_organizations=("Chennai Metro Rail Limited (CMRL)", "MoHUA", "Government of Tamil Nadu"),
        preferred_domains=("chennaimetrorail.org", "mohua.gov.in", "pib.gov.in", "tn.gov.in"),
        investigation_focus=(
            "corridor alignment, elevated/underground length, and station list",
            "rolling stock, civil package tenders, and TBM/viaduct milestones",
            "DPR approvals, PIB/Cabinet sanction, and revised completion estimates",
            "station/route alignment maps and construction photographs",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.HIGHWAY.value: CategoryStrategy(
        category=InfrastructureCategory.HIGHWAY.value,
        authoritative_organizations=("NHAI", "MoRTH", "Tamil Nadu Highways Department"),
        preferred_domains=("nhai.gov.in", "morth.nic.in", "tnhighways.tn.gov.in", "pib.gov.in"),
        investigation_focus=(
            "highway alignment, lane widening (4/6/8-laning), and major interchanges/junctions",
            "Bharatmala / DPR / package-wise EPC or HAM tender awards",
            "land acquisition progress, forest/utility clearances, and toll/bypass updates",
            "NHAI corridor maps and construction status",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.ROAD_FLYOVER.value: CategoryStrategy(
        category=InfrastructureCategory.ROAD_FLYOVER.value,
        authoritative_organizations=("Tamil Nadu Highways Department", "Greater Chennai Corporation", "CMDA"),
        preferred_domains=("tnhighways.tn.gov.in", "chennaicorporation.gov.in", "cmdachennai.gov.in", "tn.gov.in"),
        investigation_focus=(
            "flyover/grade separator length, ramp geometry, and bottleneck junctions",
            "land acquisition, traffic diversion orders, and tender work orders",
            "structural girder erection progress and revised deadlines",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.RAILWAY.value: CategoryStrategy(
        category=InfrastructureCategory.RAILWAY.value,
        authoritative_organizations=("Indian Railways", "Southern Railway", "RVNL"),
        preferred_domains=("sr.indianrailways.gov.in", "indianrailways.gov.in", "pib.gov.in"),
        investigation_focus=(
            "doubling/tripling/fourth-line track alignment and suburban halt/terminal stations",
            "Pink Book budget allocation, CRS safety inspection, and commissioning milestones",
            "MRTS / EMU integration and level-crossing elimination (ROB/RUB)",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.AIRPORT.value: CategoryStrategy(
        category=InfrastructureCategory.AIRPORT.value,
        authoritative_organizations=("Airports Authority of India (AAI)", "TIDCO", "Ministry of Civil Aviation"),
        preferred_domains=("aai.aero", "tidco.com", "pib.gov.in", "tn.gov.in"),
        investigation_focus=(
            "terminal capacity, runway expansion, and greenfield site clearance",
            "environmental clearance, land acquisition notification, and concessionaire bids",
            "road/metro airport connectivity links and master plan diagrams",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.PORT_LOGISTICS.value: CategoryStrategy(
        category=InfrastructureCategory.PORT_LOGISTICS.value,
        authoritative_organizations=("Chennai Port Authority", "Sagarmala / Ministry of Ports", "NHAI Logistics"),
        preferred_domains=("chennaiport.gov.in", "sagarmala.gov.in", "pib.gov.in", "tn.gov.in"),
        investigation_focus=(
            "berth/cargo capacity, multimodal logistics park (MMLP) area, and rail/road spurs",
            "PPP concession award, customs/ICD readiness, and port-corridor decongestion",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.INDUSTRIAL_PARKS.value: CategoryStrategy(
        category=InfrastructureCategory.INDUSTRIAL_PARKS.value,
        authoritative_organizations=("SIPCOT", "TIDCO", "Guidance Tamil Nadu"),
        preferred_domains=("sipcot.tn.gov.in", "tidco.com", "tn.gov.in", "pib.gov.in"),
        investigation_focus=(
            "acquired acreage, plot allotment status, and anchor industrial investors",
            "internal roads, power substation, CETP/water utilities, and NH/port connectivity",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.IT_PARKS.value: CategoryStrategy(
        category=InfrastructureCategory.IT_PARKS.value,
        authoritative_organizations=("ELCOT", "TIDEL Park / TIDCO", "IT & Digital Services Dept TN"),
        preferred_domains=("elcot.in", "tidco.com", "tn.gov.in"),
        investigation_focus=(
            "built-up sq.ft area, SEZ/IT tower phases, and tenant/SEZ notifications",
            "transit connectivity, arterial access, and commissioning dates",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.INDUSTRIAL_IT_PARK.value: CategoryStrategy(
        category=InfrastructureCategory.INDUSTRIAL_IT_PARK.value,
        authoritative_organizations=("SIPCOT", "TIDCO", "ELCOT", "Guidance Tamil Nadu"),
        preferred_domains=("sipcot.tn.gov.in", "tidco.com", "elcot.in", "tn.gov.in"),
        investigation_focus=(
            "industrial/IT land parcel size, utilities, and anchor commitments",
            "tenders, environmental clearances, and residential workforce catchment",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.GOVERNMENT_PROJECT.value: CategoryStrategy(
        category=InfrastructureCategory.GOVERNMENT_PROJECT.value,
        authoritative_organizations=("Government of Tamil Nadu", "CMDA", "PWD / Housing & Urban Dev"),
        preferred_domains=("tn.gov.in", "cmdachennai.gov.in", "pib.gov.in"),
        investigation_focus=(
            "Government Order (GO), administrative sanction, and nodal department",
            "land parcel location, tender award, and phased execution milestones",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.WATER_INFRASTRUCTURE.value: CategoryStrategy(
        category=InfrastructureCategory.WATER_INFRASTRUCTURE.value,
        authoritative_organizations=("CMWSSB (Chennai Metro Water)", "TWAD Board", "TN Water Resources Dept"),
        preferred_domains=("cmwssb.tn.gov.in", "twadboard.tn.gov.in", "tn.gov.in", "pib.gov.in"),
        investigation_focus=(
            "MLD treatment/desalination capacity, reservoir storage, or pipeline transmission route",
            "JICA/KfW/state funding, EPC contractor award, and municipal service coverage",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.URBAN_DEVELOPMENT.value: CategoryStrategy(
        category=InfrastructureCategory.URBAN_DEVELOPMENT.value,
        authoritative_organizations=("CMDA", "Greater Chennai Corporation (GCC)", "Tamil Nadu HUDD"),
        preferred_domains=("cmdachennai.gov.in", "chennaicorporation.gov.in", "smartcities.gov.in", "tn.gov.in"),
        investigation_focus=(
            "master plan / zoning updates, bus terminus or civic hub scope, and DPR status",
            "Smart Cities / CMDA funding, tender award, and public handover schedule",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.BRIDGES_CONNECTIVITY.value: CategoryStrategy(
        category=InfrastructureCategory.BRIDGES_CONNECTIVITY.value,
        authoritative_organizations=("Tamil Nadu Highways Department", "NHAI", "Greater Chennai Corporation"),
        preferred_domains=("tnhighways.tn.gov.in", "nhai.gov.in", "chennaicorporation.gov.in", "tn.gov.in"),
        investigation_focus=(
            "bridge/ROB span length, approach roads, and river/rail crossing details",
            "land/utility shifting status, tender award, and traffic opening date",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
    InfrastructureCategory.TRANSPORT_CONNECTIVITY.value: CategoryStrategy(
        category=InfrastructureCategory.TRANSPORT_CONNECTIVITY.value,
        authoritative_organizations=("CUMTA", "CMDA", "MTC / TN Transport Dept"),
        preferred_domains=("cmdachennai.gov.in", "tn.gov.in", "pib.gov.in"),
        investigation_focus=(
            "multimodal hub capacity, feeder bus/rail integration, and terminal operations",
            "commissioning timeline, traffic circulation, and commuter catchment",
        ),
        category_specific_sections=("route_stations_or_locations", "tender_and_contracts", "construction_progress"),
    ),
}


def get_category_strategy(category: Optional[str]) -> CategoryStrategy:
    """Return authoritative research strategy for any supported infrastructure category."""
    if not category:
        return DEFAULT_STRATEGY
    if category in CATEGORY_STRATEGIES:
        return CATEGORY_STRATEGIES[category]
    lower = category.strip().lower()
    for key, strategy in CATEGORY_STRATEGIES.items():
        if key.lower() == lower or lower in key.lower():
            return strategy
    return DEFAULT_STRATEGY


def detect_missing_project_fields(project: InfrastructureProject) -> list[str]:
    """Identify key metadata fields currently null or incomplete on an existing project."""
    missing: list[str] = []
    if not project.description:
        missing.append("detailed project scope/description")
    if not project.announcing_authority:
        missing.append("announcing or implementing authority")
    if project.announcement_date is None:
        missing.append("official announcement date")
    if not project.expected_completion_date:
        missing.append("expected completion timeline")
    if not project.estimated_cost:
        missing.append("estimated/revised budget")
    if not project.primary_location:
        missing.append("primary project location")
    if not project.district:
        missing.append("district")
    if not project.connectivity_benefits:
        missing.append("connectivity linkages")
    return missing


def build_project_deep_research_prompt(
    project: InfrastructureProject,
    existing_sources: list[InfrastructureSource],
    existing_claims: list[ProjectEvidenceClaim],
    monitored_location_names: list[str],
) -> tuple[str, CategoryStrategy, list[str]]:
    """Build a concise, category-adaptive web search prompt using stored project context."""
    strategy = get_category_strategy(project.category)
    missing_fields = detect_missing_project_fields(project)

    known_urls = [s.source_url for s in existing_sources[:8]]
    prior_claims_text = "\n".join(
        f"- [{c.claim_category}] {c.claim_text[:160]}"
        for c in existing_claims[:8]
    ) or "- None."

    orgs_text = ", ".join(strategy.authoritative_organizations)
    domains_text = ", ".join(strategy.preferred_domains)
    focus_text = "; ".join(strategy.investigation_focus)
    missing_text = (
        ", ".join(missing_fields)
        if missing_fields
        else "tenders, contract awards, construction milestones, revised cost/timeline, and official visuals"
    )
    desc_excerpt = (
        (project.description[:280].rstrip() + "...")
        if project.description and len(project.description) > 280
        else (project.description or "MISSING")
    )

    prompt = f"""
Deep-research this EXISTING Chennai/Tamil Nadu project via web search.
Do NOT repeat stored facts; find NEW, MISSING, or UPDATED facts, tenders, dates, budgets, delays, and official maps/photos.

EXISTING RECORD SUMMARY:
- ID/Name: #{project.id} {project.project_name}
- Category: {project.category} | Status: {project.status} | Verification: {project.verification_status}
- Authority: {project.announcing_authority or 'MISSING'} | Announcement Date: {project.announcement_date.isoformat() if project.announcement_date else 'MISSING'}
- Cost: {project.estimated_cost or 'MISSING'} | Completion: {project.expected_completion_date or 'MISSING'}
- Location: {project.primary_location or 'MISSING'}, District: {project.district or 'MISSING'}
- Scope Note: {desc_excerpt}
- Missing/Target Focus: {missing_text}
- Known URLs (find NEW/additional official sources): {', '.join(known_urls) if known_urls else 'None'}
- Stored Claims:
{prior_claims_text}

PRIORITIES ({strategy.category}):
- Agencies: {orgs_text} (domains: {domains_text} + reputable Indian news)
- Technical focus: {focus_text}
- Monitored Chennai corridors: {', '.join(monitored_location_names)}

COMPACT RESPONSE LIMITS & GROUNDING RULES:
1. Return AT MOST 5 most authoritative/recent new `discovered_sources` (prioritize official domains, include `source_url` & `published_date` when stated).
2. Return AT MOST 8 material `extracted_claims` covering tenders, awards, approvals, budgets, timelines, progress, or conflicts. Keep `supporting_evidence` concise (<= 25 words). Do NOT echo stored claims.
3. In `location_evidence`, include ONLY corridors with an actual established relationship (`Direct Scope`, `Indirect Corridor Association`, `Nearby – Confirmed`, or `Nearby – Unconfirmed`); omit unrelated corridors.
4. In `discovered_media`, include ONLY genuine photo/map URLs from search results (max 4; `[]` if none). NEVER invent URLs, coordinates, dates, budgets, or fake photos.
5. Preserve `missing_information_gaps` concisely and include conflicting claims whenever reliable sources disagree.
""".strip()
    return prompt, strategy, missing_fields
