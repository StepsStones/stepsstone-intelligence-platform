"""Phase C idempotent curated Chennai real-estate keyword matrix seeder.

Strictly non-destructive:
- Never deletes or overwrites existing historical metrics.
- Never fabricates competitor project names or search volumes.
- Preserves existing 28-keyword seed_keywords.py so legacy unit tests stay isolated.
"""

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.seed import normalize_location_name
from app.db.seed_keywords import normalize_keyword
from app.models.infrastructure import MonitoredLocation
from app.models.search_intelligence import KeywordMaster
from app.services.search_intelligence.collection_service import (
    DEFAULT_CHENNAI_GEO_TARGET,
    TAMIL_NADU_GEO_TARGET,
    resolve_geo_target_for_location,
)

logger = logging.getLogger(__name__)

# Format: (keyword, category, location_name_or_None, keyword_type, search_intent, priority, competitor_brand)
KeywordSeedTuple = tuple[str, str, Optional[str], str, str, str, Optional[str]]

PHASE_C_KEYWORDS: list[KeywordSeedTuple] = [
    # ------------------------------------------------------------------
    # 1. City-wide Chennai additions (generic, NEVER assigned to a corridor)
    # ------------------------------------------------------------------
    ("affordable apartments in Chennai", "Apartments & Flats", None, "city_wide", "price_research", "high", None),
    ("1 BHK flats in Chennai", "Apartments & Flats", None, "city_wide", "purchase_intent", "medium", None),
    ("4 BHK flats in Chennai", "Apartments & Flats", None, "city_wide", "purchase_intent", "low", None),
    ("ready to move flats in Chennai", "Apartments & Flats", None, "city_wide", "purchase_intent", "high", None),
    ("new launch apartments in Chennai", "Apartments & Flats", None, "city_wide", "property_discovery", "high", None),
    ("flat prices in Chennai", "Apartments & Flats", None, "city_wide", "price_research", "medium", None),
    ("RERA approved plots in Chennai", "Approved Plots", None, "city_wide", "property_approval_research", "high", None),
    ("RERA approved apartments in Chennai", "Approved Plots", None, "city_wide", "property_approval_research", "medium", None),
    ("affordable plots in Chennai", "Residential Plots", None, "city_wide", "price_research", "high", None),
    ("villa plots for sale in Chennai", "Residential Plots", None, "city_wide", "purchase_intent", "high", None),
    ("plot prices in Chennai", "Residential Plots", None, "city_wide", "price_research", "high", None),
    ("best locations to buy property in Chennai", "Property Investment", None, "city_wide", "location_research", "high", None),
    ("best area to buy plots in Chennai", "Property Investment", None, "city_wide", "location_research", "high", None),
    ("best area to invest in Chennai real estate", "Property Investment", None, "city_wide", "investment_research", "high", None),
    ("luxury villas in Chennai", "Villas", None, "city_wide", "purchase_intent", "medium", None),
    ("retirement homes in Chennai", "Senior Living", None, "city_wide", "property_discovery", "medium", None),
    ("retirement communities in Chennai", "Senior Living", None, "city_wide", "property_discovery", "low", None),
    ("gated community apartments in Chennai", "Gated Communities", None, "city_wide", "property_discovery", "medium", None),
    ("office space for sale in Chennai", "Commercial Properties", None, "city_wide", "purchase_intent", "low", None),

    # ------------------------------------------------------------------
    # 2. Brand & Competitor Watchlist (verified brand-level only; NO invented projects)
    # ------------------------------------------------------------------
    ("StepsStone Promoters", "Developers & Promoters", None, "own_brand", "brand_research", "high", "StepsStone"),
    ("StepsStone Chennai", "Developers & Promoters", None, "own_brand", "brand_research", "high", "StepsStone"),
    ("StepsStone plots Chennai", "Developers & Promoters", None, "own_brand", "brand_research", "high", "StepsStone"),
    ("StepsStone apartments Chennai", "Developers & Promoters", None, "own_brand", "brand_research", "high", "StepsStone"),
    ("Casagrand Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "high", "Casagrand"),
    ("G Square Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "high", "G Square"),
    ("Radiance Realty Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "medium", "Radiance Realty"),
    ("LML Homes Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "medium", "LML Homes"),
    ("Harmony Chennai real estate", "Competitor Branded", None, "competitor_branded", "brand_research", "low", "Harmony"),
    ("Shriram Properties Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "medium", "Shriram Properties"),
    ("TVS Emerald Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "medium", "TVS Emerald"),
    ("Puravankara Chennai", "Competitor Branded", None, "competitor_branded", "brand_research", "medium", "Puravankara"),

    # ------------------------------------------------------------------
    # 3. Corridor-Specific Keyword Matrix (all 12 monitored Chennai corridors)
    # ------------------------------------------------------------------
    # OMR (IT Corridor)
    ("apartments in OMR Chennai", "Apartments & Flats", "OMR", "corridor_specific", "property_discovery", "high", None),
    ("flats for sale in OMR", "Apartments & Flats", "OMR", "corridor_specific", "purchase_intent", "high", None),
    ("2 BHK flats in OMR", "Apartments & Flats", "OMR", "corridor_specific", "purchase_intent", "high", None),
    ("3 BHK flats in OMR", "Apartments & Flats", "OMR", "corridor_specific", "purchase_intent", "high", None),
    ("villas in OMR Chennai", "Villas", "OMR", "corridor_specific", "property_discovery", "medium", None),
    ("gated community apartments in OMR", "Gated Communities", "OMR", "corridor_specific", "property_discovery", "medium", None),
    ("DTCP approved plots in OMR", "Approved Plots", "OMR", "corridor_specific", "property_approval_research", "medium", None),
    ("apartment prices in OMR Chennai", "Apartments & Flats", "OMR", "corridor_specific", "price_research", "medium", None),

    # ECR (Coastal Luxury Belt)
    ("plots for sale in ECR Chennai", "Residential Plots", "ECR", "corridor_specific", "purchase_intent", "high", None),
    ("villas in ECR Chennai", "Villas", "ECR", "corridor_specific", "property_discovery", "high", None),
    ("luxury villas in ECR", "Villas", "ECR", "corridor_specific", "purchase_intent", "medium", None),
    ("gated community plots in ECR", "Gated Communities", "ECR", "corridor_specific", "property_discovery", "medium", None),
    ("apartments in ECR Chennai", "Apartments & Flats", "ECR", "corridor_specific", "property_discovery", "medium", None),
    ("residential land in ECR Chennai", "Residential Land", "ECR", "corridor_specific", "property_discovery", "medium", None),
    ("beach plots for sale in ECR", "Residential Plots", "ECR", "corridor_specific", "purchase_intent", "low", None),

    # Porur (Inner West Residential Hub)
    ("apartments in Porur", "Apartments & Flats", "Porur", "corridor_specific", "property_discovery", "high", None),
    ("flats for sale in Porur", "Apartments & Flats", "Porur", "corridor_specific", "purchase_intent", "high", None),
    ("2 BHK flats in Porur", "Apartments & Flats", "Porur", "corridor_specific", "purchase_intent", "high", None),
    ("3 BHK flats in Porur", "Apartments & Flats", "Porur", "corridor_specific", "purchase_intent", "high", None),
    ("new apartment projects in Porur", "Apartments & Flats", "Porur", "corridor_specific", "property_discovery", "medium", None),
    ("apartment prices in Porur", "Apartments & Flats", "Porur", "corridor_specific", "price_research", "medium", None),
    ("gated community apartments in Porur", "Gated Communities", "Porur", "corridor_specific", "property_discovery", "medium", None),
    ("plots for sale in Porur", "Residential Plots", "Porur", "corridor_specific", "purchase_intent", "high", None),

    # Tambaram (South Suburban Hub)
    ("plots for sale in Tambaram", "Residential Plots", "Tambaram", "corridor_specific", "purchase_intent", "high", None),
    ("apartments in Tambaram", "Apartments & Flats", "Tambaram", "corridor_specific", "property_discovery", "high", None),
    ("flats for sale in Tambaram", "Apartments & Flats", "Tambaram", "corridor_specific", "purchase_intent", "high", None),
    ("2 BHK flats in Tambaram", "Apartments & Flats", "Tambaram", "corridor_specific", "purchase_intent", "high", None),
    ("independent houses in Tambaram", "Residential Property", "Tambaram", "corridor_specific", "property_discovery", "medium", None),
    ("villas in Tambaram", "Villas", "Tambaram", "corridor_specific", "property_discovery", "medium", None),
    ("DTCP approved plots in Tambaram", "Approved Plots", "Tambaram", "corridor_specific", "property_approval_research", "high", None),
    ("CMDA approved plots in Tambaram", "Approved Plots", "Tambaram", "corridor_specific", "property_approval_research", "medium", None),

    # Poonamallee (West NH-48 Growth Hub)
    ("plots for sale in Poonamallee", "Residential Plots", "Poonamallee", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Poonamallee", "Approved Plots", "Poonamallee", "corridor_specific", "property_approval_research", "high", None),
    ("CMDA approved plots in Poonamallee", "Approved Plots", "Poonamallee", "corridor_specific", "property_approval_research", "medium", None),
    ("apartments in Poonamallee", "Apartments & Flats", "Poonamallee", "corridor_specific", "property_discovery", "high", None),
    ("2 BHK flats in Poonamallee", "Apartments & Flats", "Poonamallee", "corridor_specific", "purchase_intent", "medium", None),
    ("villas in Poonamallee", "Villas", "Poonamallee", "corridor_specific", "property_discovery", "medium", None),
    ("gated community plots in Poonamallee", "Gated Communities", "Poonamallee", "corridor_specific", "property_discovery", "medium", None),
    ("residential land in Poonamallee", "Residential Land", "Poonamallee", "corridor_specific", "investment_research", "medium", None),

    # Kattupakkam (Inner West Residential)
    ("apartments in Kattupakkam", "Apartments & Flats", "Kattupakkam", "corridor_specific", "property_discovery", "medium", None),
    ("flats for sale in Kattupakkam", "Apartments & Flats", "Kattupakkam", "corridor_specific", "purchase_intent", "medium", None),
    ("2 BHK flats in Kattupakkam", "Apartments & Flats", "Kattupakkam", "corridor_specific", "purchase_intent", "medium", None),
    ("plots for sale in Kattupakkam", "Residential Plots", "Kattupakkam", "corridor_specific", "purchase_intent", "medium", None),
    ("gated community flats in Kattupakkam", "Gated Communities", "Kattupakkam", "corridor_specific", "property_discovery", "low", None),
    ("new projects in Kattupakkam", "Apartments & Flats", "Kattupakkam", "corridor_specific", "property_discovery", "low", None),

    # Sriperumbudur (West Industrial Belt)
    ("plots for sale in Sriperumbudur", "Residential Plots", "Sriperumbudur", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Sriperumbudur", "Approved Plots", "Sriperumbudur", "corridor_specific", "property_approval_research", "high", None),
    ("residential land in Sriperumbudur", "Residential Land", "Sriperumbudur", "corridor_specific", "investment_research", "medium", None),
    ("land for investment in Sriperumbudur", "Property Investment", "Sriperumbudur", "corridor_specific", "investment_research", "high", None),
    ("commercial land in Sriperumbudur", "Commercial Properties", "Sriperumbudur", "corridor_specific", "purchase_intent", "low", None),
    ("plot prices in Sriperumbudur", "Residential Plots", "Sriperumbudur", "corridor_specific", "price_research", "medium", None),

    # Oragadam (South-West Industrial Belt)
    ("plots for sale in Oragadam", "Residential Plots", "Oragadam", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Oragadam", "Approved Plots", "Oragadam", "corridor_specific", "property_approval_research", "high", None),
    ("gated community plots in Oragadam", "Gated Communities", "Oragadam", "corridor_specific", "property_discovery", "medium", None),
    ("land for investment in Oragadam", "Property Investment", "Oragadam", "corridor_specific", "investment_research", "high", None),
    ("apartments in Oragadam", "Apartments & Flats", "Oragadam", "corridor_specific", "property_discovery", "low", None),
    ("plot prices in Oragadam", "Residential Plots", "Oragadam", "corridor_specific", "price_research", "medium", None),

    # Chengalpattu (South Growth Hub)
    ("plots for sale in Chengalpattu", "Residential Plots", "Chengalpattu", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Chengalpattu", "Approved Plots", "Chengalpattu", "corridor_specific", "property_approval_research", "high", None),
    ("residential land in Chengalpattu", "Residential Land", "Chengalpattu", "corridor_specific", "investment_research", "medium", None),
    ("villas in Chengalpattu", "Villas", "Chengalpattu", "corridor_specific", "property_discovery", "medium", None),
    ("apartments in Chengalpattu", "Apartments & Flats", "Chengalpattu", "corridor_specific", "property_discovery", "medium", None),
    ("gated community plots in Chengalpattu", "Gated Communities", "Chengalpattu", "corridor_specific", "property_discovery", "medium", None),
    ("plot prices in Chengalpattu", "Residential Plots", "Chengalpattu", "corridor_specific", "price_research", "medium", None),

    # Sunguvarchatram (Far West Industrial Belt)
    ("plots for sale in Sunguvarchatram", "Residential Plots", "Sunguvarchatram", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Sunguvarchatram", "Approved Plots", "Sunguvarchatram", "corridor_specific", "property_approval_research", "high", None),
    ("residential land in Sunguvarchatram", "Residential Land", "Sunguvarchatram", "corridor_specific", "investment_research", "medium", None),
    ("land for investment in Sunguvarchatram", "Property Investment", "Sunguvarchatram", "corridor_specific", "investment_research", "medium", None),
    ("plot prices in Sunguvarchatram", "Residential Plots", "Sunguvarchatram", "corridor_specific", "price_research", "low", None),

    # Maraimalai Nagar (South NH-32 Hub)
    ("plots for sale in Maraimalai Nagar", "Residential Plots", "Maraimalai Nagar", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Maraimalai Nagar", "Approved Plots", "Maraimalai Nagar", "corridor_specific", "property_approval_research", "high", None),
    ("apartments in Maraimalai Nagar", "Apartments & Flats", "Maraimalai Nagar", "corridor_specific", "property_discovery", "medium", None),
    ("2 BHK flats in Maraimalai Nagar", "Apartments & Flats", "Maraimalai Nagar", "corridor_specific", "purchase_intent", "medium", None),
    ("villas in Maraimalai Nagar", "Villas", "Maraimalai Nagar", "corridor_specific", "property_discovery", "low", None),
    ("residential land in Maraimalai Nagar", "Residential Land", "Maraimalai Nagar", "corridor_specific", "investment_research", "medium", None),

    # Guduvanchery (South NH-32 Residential Hub)
    ("plots for sale in Guduvanchery", "Residential Plots", "Guduvanchery", "corridor_specific", "purchase_intent", "high", None),
    ("DTCP approved plots in Guduvanchery", "Approved Plots", "Guduvanchery", "corridor_specific", "property_approval_research", "high", None),
    ("apartments in Guduvanchery", "Apartments & Flats", "Guduvanchery", "corridor_specific", "property_discovery", "high", None),
    ("2 BHK flats in Guduvanchery", "Apartments & Flats", "Guduvanchery", "corridor_specific", "purchase_intent", "medium", None),
    ("gated community plots in Guduvanchery", "Gated Communities", "Guduvanchery", "corridor_specific", "property_discovery", "medium", None),
    ("villas in Guduvanchery", "Villas", "Guduvanchery", "corridor_specific", "property_discovery", "medium", None),
    ("plot prices in Guduvanchery", "Residential Plots", "Guduvanchery", "corridor_specific", "price_research", "medium", None),
]


def _infer_intent_for_existing(keyword: str, keyword_type: str) -> str:
    low = keyword.lower()
    if keyword_type in ("own_brand", "competitor_branded"):
        return "brand_research"
    if any(t in low for t in ("dtcp", "cmda", "rera", "approved")):
        return "property_approval_research"
    if any(t in low for t in ("best real estate", "best land promoter", "developers in", "promoters in", "companies in")):
        return "developer_comparison"
    if any(t in low for t in ("price", "cost", "rate", "affordable")):
        return "price_research"
    if any(t in low for t in ("best places", "best area", "best location")):
        return "location_research"
    if "invest" in low:
        return "investment_research"
    if any(t in low for t in ("for sale", "buy", "bhk", "ready to move")):
        return "purchase_intent"
    return "property_discovery"


def seed_phase_c_keywords(db: Session) -> dict[str, int]:
    """Idempotently enrich existing keywords' metadata and insert curated Phase C matrix."""
    locations_by_norm = {
        loc.normalized_name: loc
        for loc in db.scalars(select(MonitoredLocation)).all()
    }
    existing_by_norm = {
        kw.normalized_keyword: kw
        for kw in db.scalars(select(KeywordMaster)).all()
    }

    enriched = 0
    for kw in existing_by_norm.values():
        changed = False
        if not kw.target_geo_constant:
            if kw.location_id:
                loc_obj = next((l for l in locations_by_norm.values() if l.id == kw.location_id), None)
                kw.target_geo_constant = (
                    resolve_geo_target_for_location(loc_obj) if loc_obj else DEFAULT_CHENNAI_GEO_TARGET
                )
            else:
                kw.target_geo_constant = DEFAULT_CHENNAI_GEO_TARGET
            changed = True
        inferred = _infer_intent_for_existing(kw.keyword, kw.keyword_type)
        if kw.search_intent == "property_discovery" and inferred != "property_discovery":
            kw.search_intent = inferred
            changed = True
        if changed:
            enriched += 1

    inserted = 0
    skipped = 0
    for kw_text, category, loc_name, kw_type, intent, priority, brand in PHASE_C_KEYWORDS:
        clean_kw = " ".join(kw_text.strip().split())
        norm = normalize_keyword(clean_kw)
        if norm in existing_by_norm:
            skipped += 1
            continue

        loc_obj = (
            locations_by_norm.get(normalize_location_name(loc_name))
            if loc_name
            else None
        )
        geo_target = (
            resolve_geo_target_for_location(loc_obj)
            if loc_obj is not None
            else DEFAULT_CHENNAI_GEO_TARGET
        )
        new_kw = KeywordMaster(
            keyword=clean_kw,
            normalized_keyword=norm,
            category=category,
            description=(
                f"Phase C curated keyword ({kw_type.replace('_', ' ')}) for {loc_obj.name}."
                if loc_obj is not None
                else f"Phase C curated keyword ({kw_type.replace('_', ' ')})."
            ),
            location_id=loc_obj.id if loc_obj is not None else None,
            keyword_type=kw_type,
            search_intent=intent,
            competitor_brand=brand,
            target_geo_constant=geo_target,
            language_constant="languageConstants/1000",
            priority=priority,
            is_active=True,
        )
        db.add(new_kw)
        existing_by_norm[norm] = new_kw
        inserted += 1

    db.commit()
    return {
        "enriched": enriched,
        "inserted": inserted,
        "skipped": skipped,
        "total_keywords": len(existing_by_norm),
    }


if __name__ == "__main__":
    from app.db.session import SessionLocal

    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as session:
        result = seed_phase_c_keywords(session)
        print("Phase C seed summary:", result)
