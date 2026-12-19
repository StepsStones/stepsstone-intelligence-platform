"""Keyword and monitored-location lookup helpers for Module 2 collection."""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.seed import normalize_location_name
from app.db.seed_keywords import normalize_keyword
from app.models.infrastructure import MonitoredLocation
from app.models.search_intelligence import KeywordMaster


def get_active_keywords(
    db: Session,
    *,
    keyword_ids: Optional[list[int]] = None,
    categories: Optional[list[str]] = None,
) -> list[KeywordMaster]:
    """Return active Module 2 keywords ordered by category and keyword text."""
    stmt = (
        select(KeywordMaster)
        .where(KeywordMaster.is_active.is_(True))
        .order_by(KeywordMaster.category.asc(), KeywordMaster.keyword.asc())
    )
    if keyword_ids:
        stmt = stmt.where(KeywordMaster.id.in_(keyword_ids))
    if categories:
        stmt = stmt.where(KeywordMaster.category.in_(categories))
    return list(db.scalars(stmt).all())


def get_active_locations(
    db: Session,
    *,
    location_names: Optional[list[str]] = None,
) -> list[MonitoredLocation]:
    """Return active Module 1 monitored locations reused by Module 2."""
    stmt = (
        select(MonitoredLocation)
        .where(MonitoredLocation.is_active.is_(True))
        .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
    )
    if location_names:
        norms = [normalize_location_name(n) for n in location_names if n.strip()]
        if norms:
            stmt = stmt.where(MonitoredLocation.normalized_name.in_(norms))
    return list(db.scalars(stmt).all())


def build_keyword_lookup(db: Session) -> dict[str, KeywordMaster]:
    """Build normalized_keyword -> KeywordMaster lookup map across all keywords."""
    rows = db.scalars(select(KeywordMaster)).all()
    return {row.normalized_keyword: row for row in rows}


def build_location_lookup(db: Session) -> dict[str, MonitoredLocation]:
    """Build normalized_name -> MonitoredLocation lookup map across all locations."""
    rows = db.scalars(select(MonitoredLocation)).all()
    return {row.normalized_name: row for row in rows}


def resolve_keyword(lookup: dict[str, KeywordMaster], raw_keyword: str) -> Optional[KeywordMaster]:
    """Resolve a raw keyword string against existing keyword_master records."""
    return lookup.get(normalize_keyword(raw_keyword))


def resolve_location(
    lookup: dict[str, MonitoredLocation], raw_location: str
) -> Optional[MonitoredLocation]:
    """Resolve a raw location string against existing monitored_locations records."""
    return lookup.get(normalize_location_name(raw_location))
