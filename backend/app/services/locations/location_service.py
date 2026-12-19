"""Business logic for managing configurable monitored Chennai growth locations."""

from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.seed import normalize_location_name
from app.models.infrastructure import MonitoredLocation, ProjectLocationMapping
from app.schemas.location import (
    MonitoredLocationCreate,
    MonitoredLocationRead,
    MonitoredLocationUpdate,
)


def list_locations(db: Session, active_only: bool = False) -> list[MonitoredLocationRead]:
    """Return monitored locations ordered by priority and name, with mapped project counts."""
    count_subquery = (
        select(
            ProjectLocationMapping.location_id,
            func.count(ProjectLocationMapping.project_id).label("project_count"),
        )
        .group_by(ProjectLocationMapping.location_id)
        .subquery()
    )

    stmt = (
        select(
            MonitoredLocation,
            func.coalesce(count_subquery.c.project_count, 0).label("project_count"),
        )
        .outerjoin(count_subquery, MonitoredLocation.id == count_subquery.c.location_id)
        .order_by(MonitoredLocation.priority.asc(), MonitoredLocation.name.asc())
    )
    if active_only:
        stmt = stmt.where(MonitoredLocation.is_active.is_(True))

    rows = db.execute(stmt).all()
    results: list[MonitoredLocationRead] = []
    for loc, count in rows:
        item = MonitoredLocationRead.model_validate(loc)
        item.project_count = int(count or 0)
        results.append(item)
    return results


def create_location(db: Session, payload: MonitoredLocationCreate) -> MonitoredLocationRead:
    """Create a new monitored location after checking for normalized duplicates."""
    clean_name = " ".join(payload.name.strip().split())
    norm = normalize_location_name(clean_name)

    existing = db.scalar(
        select(MonitoredLocation).where(MonitoredLocation.normalized_name == norm)
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Monitored location '{clean_name}' already exists.",
        )

    loc = MonitoredLocation(
        name=clean_name,
        normalized_name=norm,
        district=payload.district.strip() if payload.district else None,
        corridor=payload.corridor.strip() if payload.corridor else None,
        latitude=payload.latitude,
        longitude=payload.longitude,
        priority=payload.priority,
        is_active=payload.is_active,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(loc)
    db.commit()
    db.refresh(loc)

    result = MonitoredLocationRead.model_validate(loc)
    result.project_count = 0
    return result


def update_location(
    db: Session, location_id: int, payload: MonitoredLocationUpdate
) -> MonitoredLocationRead:
    """Update an existing monitored location."""
    loc: Optional[MonitoredLocation] = db.get(MonitoredLocation, location_id)
    if not loc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monitored location {location_id} not found.",
        )

    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        clean_name = " ".join(data["name"].strip().split())
        norm = normalize_location_name(clean_name)
        conflict = db.scalar(
            select(MonitoredLocation).where(
                MonitoredLocation.normalized_name == norm,
                MonitoredLocation.id != location_id,
            )
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Another monitored location named '{clean_name}' already exists.",
            )
        loc.name = clean_name
        loc.normalized_name = norm
        data.pop("name")

    for field, value in data.items():
        if isinstance(value, str):
            value = value.strip() or None
        setattr(loc, field, value)

    db.commit()
    db.refresh(loc)

    count = db.scalar(
        select(func.count(ProjectLocationMapping.project_id)).where(
            ProjectLocationMapping.location_id == loc.id
        )
    )
    result = MonitoredLocationRead.model_validate(loc)
    result.project_count = int(count or 0)
    return result
