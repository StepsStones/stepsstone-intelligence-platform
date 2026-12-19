"""Validation, normalization, and source verification for extracted infrastructure projects."""

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.models.enums import (
    InfrastructureCategory,
    ProjectStatus,
    VerificationStatus,
)
from app.services.research.openai_client import CitedSource
from app.services.research.web_research_agent import RawDiscoveredProject

logger = logging.getLogger(__name__)

PLACEHOLDER_STRINGS = {
    "",
    "n/a",
    "na",
    "none",
    "null",
    "unknown",
    "not available",
    "not specified",
    "unavailable",
    "tbd",
    "to be announced",
    "-",
}

OFFICIAL_DOMAINS = (
    "gov.in",
    "nic.in",
    "sansad.in",
    "chennaimetrorail.org",
    "cmdachennai.gov.in",
    "chennaicorporation.gov.in",
    "nhai.gov.in",
    "morth.nic.in",
    "pib.gov.in",
    "aai.aero",
    "indianrailways.gov.in",
    "sr.indianrailways.gov.in",
    "chennaiport.gov.in",
    "sagarmala.gov.in",
    "sipcot.tn.gov.in",
    "elcot.in",
    "tidco.com",
    "tnhighways.tn.gov.in",
    "cmwssb.tn.gov.in",
    "twadboard.tn.gov.in",
    "tn.gov.in",
)

REPUTABLE_NEWS_DOMAINS = (
    "thehindu.com",
    "thehindubusinessline.com",
    "newindianexpress.com",
    "indianexpress.com",
    "timesofindia.indiatimes.com",
    "economictimes.indiatimes.com",
    "dtnext.in",
    "deccanherald.com",
    "hindustantimes.com",
    "livemint.com",
    "moneycontrol.com",
    "thenewsminute.com",
    "constructionworld.in",
    "metrorailnews.in",
    "themetrorailguy.com",
)

BLOCKED_PLACEHOLDER_DOMAINS = ("example.com", "example.org", "localhost", "127.0.0.1")

CATEGORY_SYNONYMS: dict[str, str] = {
    "metro": InfrastructureCategory.METRO_RAIL.value,
    "metro rail": InfrastructureCategory.METRO_RAIL.value,
    "cmrl": InfrastructureCategory.METRO_RAIL.value,
    "highway": InfrastructureCategory.HIGHWAY.value,
    "national highway": InfrastructureCategory.HIGHWAY.value,
    "state highway": InfrastructureCategory.HIGHWAY.value,
    "national & state highway": InfrastructureCategory.HIGHWAY.value,
    "expressway": InfrastructureCategory.HIGHWAY.value,
    "road": InfrastructureCategory.ROAD_FLYOVER.value,
    "flyover": InfrastructureCategory.ROAD_FLYOVER.value,
    "road expansion": InfrastructureCategory.ROAD_FLYOVER.value,
    "road expansion & flyover": InfrastructureCategory.ROAD_FLYOVER.value,
    "airport": InfrastructureCategory.AIRPORT.value,
    "airport & aviation": InfrastructureCategory.AIRPORT.value,
    "aviation": InfrastructureCategory.AIRPORT.value,
    "rail": InfrastructureCategory.RAILWAY.value,
    "railway": InfrastructureCategory.RAILWAY.value,
    "suburban rail": InfrastructureCategory.RAILWAY.value,
    "railway & suburban rail": InfrastructureCategory.RAILWAY.value,
    "industrial parks & sipcot": InfrastructureCategory.INDUSTRIAL_PARKS.value,
    "industrial park": InfrastructureCategory.INDUSTRIAL_PARKS.value,
    "sipcot": InfrastructureCategory.INDUSTRIAL_PARKS.value,
    "it parks & technology hubs": InfrastructureCategory.IT_PARKS.value,
    "technology hub": InfrastructureCategory.IT_PARKS.value,
    "it park": InfrastructureCategory.IT_PARKS.value,
    "industrial & it park": InfrastructureCategory.INDUSTRIAL_IT_PARK.value,
    "industrial": InfrastructureCategory.INDUSTRIAL_IT_PARK.value,
    "port": InfrastructureCategory.PORT_LOGISTICS.value,
    "logistics": InfrastructureCategory.PORT_LOGISTICS.value,
    "port & logistics": InfrastructureCategory.PORT_LOGISTICS.value,
    "ports and logistics": InfrastructureCategory.PORT_LOGISTICS.value,
    "government development project": InfrastructureCategory.GOVERNMENT_PROJECT.value,
    "government": InfrastructureCategory.GOVERNMENT_PROJECT.value,
    "water supply & infrastructure": InfrastructureCategory.WATER_INFRASTRUCTURE.value,
    "water supply": InfrastructureCategory.WATER_INFRASTRUCTURE.value,
    "desalination": InfrastructureCategory.WATER_INFRASTRUCTURE.value,
    "water infrastructure": InfrastructureCategory.WATER_INFRASTRUCTURE.value,
    "urban development": InfrastructureCategory.URBAN_DEVELOPMENT.value,
    "smart city": InfrastructureCategory.URBAN_DEVELOPMENT.value,
    "cmda": InfrastructureCategory.URBAN_DEVELOPMENT.value,
    "bridges & connectivity": InfrastructureCategory.BRIDGES_CONNECTIVITY.value,
    "bridge": InfrastructureCategory.BRIDGES_CONNECTIVITY.value,
    "transport": InfrastructureCategory.TRANSPORT_CONNECTIVITY.value,
    "transport & connectivity": InfrastructureCategory.TRANSPORT_CONNECTIVITY.value,
    "bus terminus": InfrastructureCategory.TRANSPORT_CONNECTIVITY.value,
}

STATUS_SYNONYMS: dict[str, str] = {
    "new": ProjectStatus.NEW.value,
    "newly announced": ProjectStatus.NEW.value,
    "announced": ProjectStatus.NEW.value,
    "ongoing": ProjectStatus.ONGOING.value,
    "under construction": ProjectStatus.ONGOING.value,
    "in progress": ProjectStatus.ONGOING.value,
    "completed": ProjectStatus.COMPLETED.value,
    "operational": ProjectStatus.COMPLETED.value,
    "inaugurated": ProjectStatus.COMPLETED.value,
    "proposed": ProjectStatus.PROPOSED.value,
    "planned": ProjectStatus.PROPOSED.value,
    "dpr": ProjectStatus.PROPOSED.value,
    "awaiting approval": ProjectStatus.AWAITING_APPROVAL.value,
    "awaiting_approval": ProjectStatus.AWAITING_APPROVAL.value,
    "pending approval": ProjectStatus.AWAITING_APPROVAL.value,
    "for approval": ProjectStatus.AWAITING_APPROVAL.value,
}


def clean_optional_text(value: Optional[str], max_length: Optional[int] = None) -> Optional[str]:
    """Return stripped text or None when empty or placeholder, optionally capped to max_length."""
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    if cleaned.lower() in PLACEHOLDER_STRINGS:
        return None
    if max_length and len(cleaned) > max_length:
        return cleaned[: max_length - 3].rstrip() + "..."
    return cleaned


def parse_optional_date(raw_date: Optional[str]) -> Optional[date]:
    """Parse explicit date strings without fabricating missing day/month components."""
    cleaned = clean_optional_text(raw_date)
    if not cleaned:
        return None

    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def normalize_category(raw_category: Optional[str]) -> str:
    """Map freeform category text to a standard InfrastructureCategory value."""
    cleaned = clean_optional_text(raw_category)
    if not cleaned:
        return InfrastructureCategory.OTHER.value
    lower = cleaned.lower()
    if lower in CATEGORY_SYNONYMS:
        return CATEGORY_SYNONYMS[lower]
    for key, canonical in CATEGORY_SYNONYMS.items():
        if key in lower:
            return canonical
    return InfrastructureCategory.OTHER.value


def normalize_status(raw_status: Optional[str]) -> str:
    """Map freeform status text to a standard ProjectStatus value."""
    cleaned = clean_optional_text(raw_status)
    if not cleaned:
        return ProjectStatus.PROPOSED.value
    lower = cleaned.lower().replace("-", " ")
    if lower in STATUS_SYNONYMS:
        return STATUS_SYNONYMS[lower]
    for key, canonical in STATUS_SYNONYMS.items():
        if key in lower:
            return canonical
    return ProjectStatus.PROPOSED.value


def classify_source_url(url: str) -> tuple[bool, Optional[str], str, bool]:
    """Validate URL and classify domain reliability.

    Returns: (is_valid_url, domain, source_type, is_official)
    """
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False, None, "invalid", False

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, None, "invalid", False

    domain = parsed.netloc.lower()
    if domain.startswith("www."):
        domain = domain[4:]

    if any(domain == bad or domain.endswith(f".{bad}") for bad in BLOCKED_PLACEHOLDER_DOMAINS):
        return False, domain, "invalid", False

    if any(domain == off or domain.endswith(f".{off}") for off in OFFICIAL_DOMAINS):
        source_type = (
            "government"
            if domain.endswith(("gov.in", "nic.in", "sansad.in"))
            else "statutory_body"
        )
        return True, domain, source_type, True

    if any(domain == news or domain.endswith(f".{news}") for news in REPUTABLE_NEWS_DOMAINS):
        return True, domain, "news", False

    return True, domain, "other", False


def sanitize_real_estate_impact(text: Optional[str]) -> Optional[str]:
    """Ensure impact text avoids unsupported guarantees of price increases."""
    cleaned = clean_optional_text(text)
    if not cleaned:
        return None
    # Soften deterministic price-appreciation claims when present
    pattern = re.compile(r"\b(will|guaranteed to)\s+(increase|skyrocket|surge|double)\b", re.I)
    return pattern.sub("may influence", cleaned)


class ValidatedInfrastructureProject(BaseModel):
    """Normalized, verified infrastructure project ready for intelligence & persistence."""

    project_name: str
    category: str
    description: Optional[str] = None
    announcing_authority: Optional[str] = None
    announcement_date: Optional[date] = None
    expected_completion_date: Optional[str] = None
    status: str
    estimated_cost: Optional[str] = None
    primary_location: Optional[str] = None
    district: Optional[str] = None
    nearby_growth_corridors: list[str] = Field(default_factory=list)
    connectivity_benefits: Optional[str] = None
    real_estate_impact: Optional[str] = None
    source_title: Optional[str] = None
    source_url: str
    source_domain: str
    source_type: str
    is_official: bool
    verification_status: str


@dataclass
class ValidationReport:
    """Output of validating a batch of raw extracted projects."""

    valid_projects: list[ValidatedInfrastructureProject]
    rejected_count: int
    rejection_reasons: list[str]


def validate_extracted_projects(
    raw_projects: list[RawDiscoveredProject],
    citations: Optional[list[CitedSource]] = None,
) -> ValidationReport:
    """Validate and normalize raw AI-extracted projects into strict database-ready records."""
    cited_urls = {c.url.strip() for c in (citations or []) if c.url}
    valid_projects: list[ValidatedInfrastructureProject] = []
    rejection_reasons: list[str] = []

    for raw in raw_projects:
        name = clean_optional_text(raw.project_name)
        if not name or len(name) < 4:
            rejection_reasons.append("Rejected record with missing or too-short project_name.")
            continue

        is_valid_url, domain, source_type, is_official = classify_source_url(raw.source_url or "")
        if not is_valid_url or not domain:
            rejection_reasons.append(f"Rejected '{name}': invalid or placeholder source_url.")
            continue

        clean_url = raw.source_url.strip()
        announcement_dt = parse_optional_date(raw.announcement_date)
        authority = clean_optional_text(raw.announcing_authority)

        # Deterministic verification status based on source tier + citation presence.
        # Phase 5 strict rule: reputable news alone never qualifies as fully 'verified'
        # without official government/implementing-agency/tender-portal corroboration.
        if is_official:
            verification = VerificationStatus.VERIFIED.value
        elif source_type == "news" and (not cited_urls or clean_url in cited_urls):
            verification = VerificationStatus.PARTIALLY_VERIFIED.value
        elif source_type == "news":
            verification = VerificationStatus.PARTIALLY_VERIFIED.value
        else:
            verification = VerificationStatus.UNVERIFIED.value

        corridors: list[str] = []
        seen_c: set[str] = set()
        for item in raw.nearby_growth_corridors or []:
            c_clean = clean_optional_text(item)
            if c_clean and c_clean.lower() not in seen_c:
                seen_c.add(c_clean.lower())
                corridors.append(c_clean)

        valid_projects.append(
            ValidatedInfrastructureProject(
                project_name=name[:500],
                category=normalize_category(raw.category),
                description=clean_optional_text(raw.description),
                announcing_authority=clean_optional_text(authority, max_length=255),
                announcement_date=announcement_dt,
                expected_completion_date=clean_optional_text(
                    raw.expected_completion_date, max_length=500
                ),
                status=normalize_status(raw.status),
                estimated_cost=clean_optional_text(raw.estimated_cost, max_length=500),
                primary_location=clean_optional_text(raw.relevant_location, max_length=500),
                district=clean_optional_text(raw.district, max_length=120),
                nearby_growth_corridors=corridors,
                connectivity_benefits=clean_optional_text(raw.connectivity_benefits),
                real_estate_impact=sanitize_real_estate_impact(raw.possible_real_estate_impact),
                source_title=clean_optional_text(raw.source_title, max_length=500),
                source_url=clean_url[:2048],
                source_domain=domain[:255],
                source_type=source_type,
                is_official=is_official,
                verification_status=verification,
            )
        )

    return ValidationReport(
        valid_projects=valid_projects,
        rejected_count=len(rejection_reasons),
        rejection_reasons=rejection_reasons,
    )
