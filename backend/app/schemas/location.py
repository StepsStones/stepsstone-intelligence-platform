"""Pydantic schemas for monitored locations."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class MonitoredLocationBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    district: Optional[str] = Field(default=None, max_length=120)
    corridor: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    priority: int = Field(default=1, ge=1, le=5)
    is_active: bool = Field(default=True)
    notes: Optional[str] = Field(default=None, max_length=1000)


class MonitoredLocationCreate(MonitoredLocationBase):
    """Payload to add a new monitored Chennai corridor location."""


class MonitoredLocationUpdate(BaseModel):
    """Payload to update an existing monitored location."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    district: Optional[str] = Field(default=None, max_length=120)
    corridor: Optional[str] = Field(default=None, max_length=150)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    priority: Optional[int] = Field(default=None, ge=1, le=5)
    is_active: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=1000)


class MonitoredLocationRead(MonitoredLocationBase):
    """Monitored location returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    normalized_name: str
    project_count: int = 0
    created_at: datetime
    updated_at: datetime
