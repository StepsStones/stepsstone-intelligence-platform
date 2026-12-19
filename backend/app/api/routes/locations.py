"""API routes for managing monitored Chennai & growth-corridor locations."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.location import (
    MonitoredLocationCreate,
    MonitoredLocationRead,
    MonitoredLocationUpdate,
)
from app.services.locations import location_service

router = APIRouter(prefix="/locations", tags=["Monitored Locations"])


@router.get("", response_model=list[MonitoredLocationRead], summary="List monitored locations")
def get_locations(
    active_only: bool = Query(default=False, description="Return only active locations"),
    db: Session = Depends(get_db),
) -> list[MonitoredLocationRead]:
    """List all configurable monitored locations with mapped project counts."""
    return location_service.list_locations(db, active_only=active_only)


@router.post(
    "",
    response_model=MonitoredLocationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add monitored location",
)
def add_location(
    payload: MonitoredLocationCreate,
    db: Session = Depends(get_db),
) -> MonitoredLocationRead:
    """Add a new Chennai or surrounding corridor location to monitor."""
    return location_service.create_location(db, payload)


@router.patch(
    "/{location_id}",
    response_model=MonitoredLocationRead,
    summary="Update monitored location",
)
def edit_location(
    location_id: int,
    payload: MonitoredLocationUpdate,
    db: Session = Depends(get_db),
) -> MonitoredLocationRead:
    """Update properties, priority, or active status of a monitored location."""
    return location_service.update_location(db, location_id, payload)
