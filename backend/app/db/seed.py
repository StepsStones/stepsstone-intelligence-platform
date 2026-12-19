"""Initial seed data for StepsStone monitored Chennai growth corridor locations."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.infrastructure import MonitoredLocation

DEFAULT_LOCATIONS = [
    {
        "name": "Poonamallee",
        "district": "Tiruvallur",
        "corridor": "West Chennai - NH48 Corridor",
        "priority": 1,
        "notes": "Key metro Phase 2 terminus and western suburban growth hub.",
    },
    {
        "name": "Sriperumbudur",
        "district": "Kanchipuram",
        "corridor": "NH48 Industrial Corridor",
        "priority": 1,
        "notes": "Major manufacturing, electronics, and proposed greenfield airport belt.",
    },
    {
        "name": "Oragadam",
        "district": "Kanchipuram",
        "corridor": "Oragadam - Sriperumbudur Industrial Belt",
        "priority": 1,
        "notes": "Automotive and industrial logistics hub connecting GST and NH48.",
    },
    {
        "name": "Chengalpattu",
        "district": "Chengalpattu",
        "corridor": "GST Road - Southern Corridor",
        "priority": 1,
        "notes": "District headquarters and southern rail/highway junction.",
    },
    {
        "name": "Tambaram",
        "district": "Chengalpattu",
        "corridor": "GST Road - Southern Suburban Hub",
        "priority": 1,
        "notes": "Major suburban rail terminal, ORR junction, and southern gateway.",
    },
    {
        "name": "ECR",
        "district": "Chengalpattu / Chennai",
        "corridor": "East Coast Road Corridor",
        "priority": 1,
        "notes": "Coastal residential and tourism corridor along East Coast Road.",
    },
    {
        "name": "OMR",
        "district": "Chennai / Chengalpattu",
        "corridor": "Old Mahabalipuram Road IT Corridor",
        "priority": 1,
        "notes": "Primary IT/ITES corridor served by Metro Phase 2 Corridor 3.",
    },
    {
        "name": "Kattupakkam",
        "district": "Tiruvallur",
        "corridor": "Mount-Poonamallee High Road Corridor",
        "priority": 2,
        "notes": "High-density residential node between Porur and Poonamallee.",
    },
    {
        "name": "Porur",
        "district": "Chennai / Tiruvallur",
        "corridor": "West Chennai - Arcot & Mount-Poonamallee Junction",
        "priority": 1,
        "notes": "Major transit interchange for Metro Phase 2 and IT parks.",
    },
    {
        "name": "Sunguvarchatram",
        "district": "Kanchipuram",
        "corridor": "NH48 - Sriperumbudur Extension",
        "priority": 2,
        "notes": "Emerging industrial and residential catchment along NH48.",
    },
    {
        "name": "Maraimalai Nagar",
        "district": "Chengalpattu",
        "corridor": "GST Road - NH32 Industrial & Residential Belt",
        "priority": 2,
        "notes": "SIDCO industrial estate and suburban rail growth corridor.",
    },
    {
        "name": "Guduvanchery",
        "district": "Chengalpattu",
        "corridor": "GST Road - Kilambakkam Transit Corridor",
        "priority": 1,
        "notes": "Rapidly growing residential hub near Kilambakkam bus terminus.",
    },
]


def normalize_location_name(name: str) -> str:
    """Normalize a location name for case-insensitive matching."""
    return " ".join(name.strip().lower().split())


def seed_default_locations(db: Session) -> int:
    """Insert default monitored locations if missing. Returns count of newly inserted rows."""
    inserted = 0
    existing_names = set(db.scalars(select(MonitoredLocation.normalized_name)).all())

    for item in DEFAULT_LOCATIONS:
        norm = normalize_location_name(item["name"])
        if norm in existing_names:
            continue
        location = MonitoredLocation(
            name=item["name"],
            normalized_name=norm,
            district=item["district"],
            corridor=item["corridor"],
            priority=item["priority"],
            is_active=True,
            notes=item["notes"],
        )
        db.add(location)
        existing_names.add(norm)
        inserted += 1

    if inserted:
        db.commit()
    return inserted
