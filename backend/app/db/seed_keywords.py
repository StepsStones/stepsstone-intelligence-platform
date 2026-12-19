"""Idempotent Chennai property keyword seeding for Module 2 (Search Intelligence)."""

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.seed import normalize_location_name
from app.models.infrastructure import MonitoredLocation
from app.models.search_enums import KeywordCategory
from app.models.search_intelligence import KeywordMaster

logger = logging.getLogger(__name__)

DEFAULT_KEYWORDS: list[dict[str, Optional[str]]] = [
    # 1-2: Residential Plots
    {
        "keyword": "plots in Chennai",
        "category": KeywordCategory.RESIDENTIAL_PLOTS.value,
        "description": "Broad buyer intent for residential plots across Chennai.",
        "location_name": None,
    },
    {
        "keyword": "plots for sale in Chennai",
        "category": KeywordCategory.RESIDENTIAL_PLOTS.value,
        "description": "Direct purchase intent for residential plots in Chennai.",
        "location_name": None,
    },
    # 3-4: Approved Plots
    {
        "keyword": "DTCP approved plots in Chennai",
        "category": KeywordCategory.APPROVED_PLOTS.value,
        "description": "Buyer searches for DTCP-approved residential layouts in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "CMDA approved plots in Chennai",
        "category": KeywordCategory.APPROVED_PLOTS.value,
        "description": "Buyer searches for CMDA-approved plots in Chennai metropolitan area.",
        "location_name": None,
    },
    # 5-6: Residential Land
    {
        "keyword": "residential land for sale in Chennai",
        "category": KeywordCategory.RESIDENTIAL_LAND.value,
        "description": "End-user residential land purchase searches in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "land for sale in Chennai",
        "category": KeywordCategory.RESIDENTIAL_LAND.value,
        "description": "Broad land-for-sale buyer intent across Chennai.",
        "location_name": None,
    },
    # 7-8: Property Investment
    {
        "keyword": "land for investment in Chennai",
        "category": KeywordCategory.PROPERTY_INVESTMENT.value,
        "description": "Investor search intent evaluating land opportunities in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "best places to buy land in Chennai",
        "category": KeywordCategory.PROPERTY_INVESTMENT.value,
        "description": "Comparative buyer and investor search for high-potential land belts.",
        "location_name": None,
    },
    # 9-13: Apartments & Flats
    {
        "keyword": "apartments in Chennai",
        "category": KeywordCategory.APARTMENTS_AND_FLATS.value,
        "description": "General apartment residential demand in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "flats for sale in Chennai",
        "category": KeywordCategory.APARTMENTS_AND_FLATS.value,
        "description": "Direct buyer intent for flats across Chennai.",
        "location_name": None,
    },
    {
        "keyword": "2 BHK flats in Chennai",
        "category": KeywordCategory.APARTMENTS_AND_FLATS.value,
        "description": "Mid-segment 2 BHK flat buyer demand in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "3 BHK flats in Chennai",
        "category": KeywordCategory.APARTMENTS_AND_FLATS.value,
        "description": "Family-segment 3 BHK flat buyer demand in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "luxury apartments in Chennai",
        "category": KeywordCategory.APARTMENTS_AND_FLATS.value,
        "description": "Premium and luxury apartment search demand in Chennai.",
        "location_name": None,
    },
    # 14: Villas
    {
        "keyword": "villas for sale in Chennai",
        "category": KeywordCategory.VILLAS.value,
        "description": "Buyer intent for villa developments in Chennai.",
        "location_name": None,
    },
    # 15: Residential Property
    {
        "keyword": "independent houses for sale in Chennai",
        "category": KeywordCategory.RESIDENTIAL_PROPERTY.value,
        "description": "Buyer searches for independent residential houses in Chennai.",
        "location_name": None,
    },
    # 16-17: Gated Communities
    {
        "keyword": "gated community plots in Chennai",
        "category": KeywordCategory.GATED_COMMUNITIES.value,
        "description": "Buyer interest in plotted gated communities across Chennai.",
        "location_name": None,
    },
    {
        "keyword": "gated community villas in Chennai",
        "category": KeywordCategory.GATED_COMMUNITIES.value,
        "description": "Buyer interest in gated villa communities across Chennai.",
        "location_name": None,
    },
    # 18-23: Developers & Promoters
    {
        "keyword": "real estate developers in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "Brand and developer discovery searches in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "best real estate developers in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "High-intent comparison searches for top Chennai developers.",
        "location_name": None,
    },
    {
        "keyword": "land promoters in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "Direct searches for plotted layout and land promoters in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "best land promoters in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "High-intent comparative searches for trusted land promoters.",
        "location_name": None,
    },
    {
        "keyword": "property developers in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "General property developer discovery queries in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "real estate companies in Chennai",
        "category": KeywordCategory.DEVELOPERS_AND_PROMOTERS.value,
        "description": "Corporate real-estate company discovery queries in Chennai.",
        "location_name": None,
    },
    # 24-25: Commercial Properties
    {
        "keyword": "commercial land for sale in Chennai",
        "category": KeywordCategory.COMMERCIAL_PROPERTIES.value,
        "description": "Commercial land acquisition search intent in Chennai.",
        "location_name": None,
    },
    {
        "keyword": "commercial property for sale in Chennai",
        "category": KeywordCategory.COMMERCIAL_PROPERTIES.value,
        "description": "Commercial real-estate buyer intent in Chennai.",
        "location_name": None,
    },
    # 26-27: Residential Plots (Near Chennai)
    {
        "keyword": "plots near Chennai",
        "category": KeywordCategory.RESIDENTIAL_PLOTS.value,
        "description": "Peripheral and suburban plotted land search intent around Chennai.",
        "location_name": None,
    },
    {
        "keyword": "residential plots near Chennai",
        "category": KeywordCategory.RESIDENTIAL_PLOTS.value,
        "description": "Suburban end-user residential plot search demand near Chennai.",
        "location_name": None,
    },
    # 28: Senior Living
    {
        "keyword": "senior living homes in Chennai",
        "category": KeywordCategory.SENIOR_LIVING.value,
        "description": "Demand for retirement and senior-living residential communities in Chennai.",
        "location_name": None,
    },
]


def normalize_keyword(keyword: str) -> str:
    """Normalize keyword text for case-insensitive duplicate prevention."""
    return " ".join(keyword.strip().lower().split())


def seed_default_keywords(db: Session) -> int:
    """Insert Chennai property keyword configurations idempotently without fake metrics."""
    existing_norm = set(db.scalars(select(KeywordMaster.normalized_keyword)).all())
    locations_by_norm = {
        loc.normalized_name: loc.id
        for loc in db.scalars(select(MonitoredLocation)).all()
    }

    inserted = 0
    for item in DEFAULT_KEYWORDS:
        kw_text = " ".join((item["keyword"] or "").strip().split())
        norm = normalize_keyword(kw_text)
        if not kw_text or norm in existing_norm:
            continue

        loc_id: Optional[int] = None
        if item.get("location_name"):
            loc_id = locations_by_norm.get(normalize_location_name(item["location_name"]))

        db.add(
            KeywordMaster(
                keyword=kw_text,
                normalized_keyword=norm,
                category=item["category"] or KeywordCategory.RESIDENTIAL_PLOTS.value,
                description=item.get("description"),
                location_id=loc_id,
                is_active=True,
            )
        )
        existing_norm.add(norm)
        inserted += 1

    if inserted:
        db.commit()
    return inserted


if __name__ == "__main__":
    from app.db.session import SessionLocal

    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as session:
        count = seed_default_keywords(session)
        print(f"Seeded {count} Module 2 property keywords")
