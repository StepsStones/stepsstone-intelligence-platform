"""Tests for Custom Keyword Research workflow (mocked Google Ads — zero live calls)."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import require_admin_user, require_authenticated_user
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.search_intelligence import KeywordMaster, KeywordMetric, KeywordResearchRun
from app.services.search_intelligence.adapters.base import (
    GoogleAdsKeywordMetricResult,
    MonthlySearchVolume,
)


@pytest.fixture()
def test_ctx():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    app = create_app()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[require_authenticated_user] = lambda: {"sub": "admin", "role": "admin"}
    app.dependency_overrides[require_admin_user] = lambda: {"sub": "admin", "role": "admin"}

    yield TestClient(app), TestingSession, app
    app.dependency_overrides.clear()


def test_check_cache_returns_cached_without_api_ops(test_ctx):
    client, SessionLocal, _ = test_ctx
    with SessionLocal() as db:
        kw = KeywordMaster(
            keyword="apartments in porur",
            normalized_keyword="apartments in porur",
            category="Apartments",
            is_active=True,
        )
        db.add(kw)
        db.flush()
        db.add(
            KeywordMetric(
                keyword_id=kw.id,
                search_period="2026-11",
                average_monthly_searches=1000,
                google_reported_avg_searches=950,
                source_type="google_ads_api",
                provenance="test",
            )
        )
        db.commit()

    resp = client.post(
        "/api/v1/search-intelligence/custom-keywords/check-cache",
        json={"keywords": ["  Apartments   in Porur ", "apartments in porur"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["cached"]) == 1
    assert body["proposed_api_operations"] == 0
    assert body["requires_confirmation"] is False


def test_check_cache_flags_unsupported_geo(test_ctx):
    client, _, _ = test_ctx
    resp = client.post(
        "/api/v1/search-intelligence/custom-keywords/check-cache",
        json={"keywords": ["flats in chennai"], "geo_target_constant": "geoTargetConstants/999999"},
    )
    assert resp.status_code == 400


def test_research_requires_explicit_confirmation(test_ctx):
    client, _, _ = test_ctx
    resp = client.post(
        "/api/v1/search-intelligence/custom-keywords/research",
        json={"keywords": ["3 bhk flats in velachery"], "confirmed": False},
    )
    assert resp.status_code == 400


def test_research_mocked_and_save_custom_keyword(test_ctx):
    client, SessionLocal, _ = test_ctx
    mock_hist = [
        GoogleAdsKeywordMetricResult(
            keyword="3 bhk flats in velachery",
            average_monthly_searches=880,
            competition_level="MEDIUM",
            competition_index=55,
            low_top_of_page_bid_micros=15_000_000,
            high_top_of_page_bid_micros=42_000_000,
            provenance="mock_google_ads_test",
            monthly_volumes=[
                MonthlySearchVolume(year=2026, month=10, search_period="2026-10", monthly_searches=720),
                MonthlySearchVolume(year=2026, month=11, search_period="2026-11", monthly_searches=880),
            ],
        )
    ]
    mock_ideas = [
        GoogleAdsKeywordMetricResult(
            keyword="apartments in velachery",
            average_monthly_searches=1600,
            competition_level="HIGH",
            competition_index=70,
            provenance="mock_google_ads_test",
            monthly_volumes=[],
        )
    ]

    with (
        patch(
            "app.services.search_intelligence.adapters.google_ads_adapter.GoogleAdsAdapter.get_historical_metrics",
            return_value=mock_hist,
        ),
        patch(
            "app.services.search_intelligence.adapters.google_ads_adapter.GoogleAdsAdapter.generate_keyword_ideas_page",
            return_value=(mock_ideas, None),
        ),
    ):
        resp = client.post(
            "/api/v1/search-intelligence/custom-keywords/research",
            json={
                "keywords": ["3 bhk flats in velachery"],
                "geo_target_constant": "geoTargetConstants/1007809",
                "include_related": True,
                "confirmed": True,
            },
        )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["results"]) == 1
    assert data["results"][0]["observed_period_growth_pct"] == 22.2
    assert len(data["related_suggestions"]) == 1

    with SessionLocal() as db:
        runs = db.query(KeywordResearchRun).filter_by(trigger_type="custom_keyword_research").all()
        assert len(runs) == 1
        assert runs[0].execution_status == "completed"

    # Save researched keyword + one unresearched pending keyword
    save_resp = client.post(
        "/api/v1/search-intelligence/custom-keywords/save",
        json={
            "items": [
                {**data["results"][0], "category": "Apartments"},
                {"keyword": "luxury villas in ecr", "category": "Villas"},
            ]
        },
    )
    assert save_resp.status_code == 201
    sbody = save_resp.json()
    assert sbody["saved_count"] == 2
    assert sbody["metrics_saved"] == 2

    # Saving duplicate skips without error
    dup_resp = client.post(
        "/api/v1/search-intelligence/custom-keywords/save",
        json={"items": [{"keyword": "3 BHK Flats in Velachery", "category": "Apartments"}]},
    )
    assert dup_resp.status_code == 201
    assert dup_resp.json()["saved_count"] == 0
    assert len(dup_resp.json()["skipped_duplicates"]) == 1
