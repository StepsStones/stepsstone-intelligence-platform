"""Domain enumerations for Module 2 (Google Search Data Intelligence AI)."""

from enum import StrEnum


class KeywordCategory(StrEnum):
    """Structured Chennai real-estate property keyword categories."""

    RESIDENTIAL_PLOTS = "Residential Plots"
    APPROVED_PLOTS = "Approved Plots"
    RESIDENTIAL_LAND = "Residential Land"
    PROPERTY_INVESTMENT = "Property Investment"
    APARTMENTS_AND_FLATS = "Apartments & Flats"
    VILLAS = "Villas"
    RESIDENTIAL_PROPERTY = "Residential Property"
    GATED_COMMUNITIES = "Gated Communities"
    DEVELOPERS_AND_PROMOTERS = "Developers & Promoters"
    COMMERCIAL_PROPERTIES = "Commercial Properties"
    SENIOR_LIVING = "Senior Living"


class SearchSourceType(StrEnum):
    """Provenance source type for live search metrics."""

    GOOGLE_ADS_API = "google_ads_api"
    GOOGLE_TRENDS_OFFICIAL = "google_trends_official_alpha"
    GOOGLE_TRENDS_UNOFFICIAL = "google_trends_unofficial"


class TrendDirection(StrEnum):
    """Observed search-interest trend direction."""

    RISING = "rising"
    STABLE = "stable"
    DECLINING = "declining"
    INSUFFICIENT_DATA = "insufficient_data"


class KeywordRunStatus(StrEnum):
    """Execution status of a Module 2 keyword research run."""

    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    INSUFFICIENT_DATA = "insufficient_data"
