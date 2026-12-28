"""Phase E & Phase F mocked regression tests: PDF/Excel, formula injection, scheduler & SMTP."""

import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.main import app
from app.models.search_enums import SearchSourceType
from app.models.search_intelligence import KeywordMaster, KeywordMetric
from app.services.search_intelligence.adapters.base import (
    BaseKeywordPlannerAdapter,
    GoogleAdsKeywordMetricResult,
    GoogleAdsKeywordRequest,
    MonthlySearchVolume,
)
from app.services.search_intelligence.automation_service import (
    WORKFLOW_KEY_SEARCH,
    check_monthly_freshness,
    get_or_init_search_schedule,
    run_search_automation_pipeline,
    set_search_schedule_enabled,
    validate_email_recipients,
)
from app.services.search_intelligence.export_service import (
    generate_consolidated_pdf_bytes,
    generate_management_excel_bytes,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    seed_default_locations(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class MockAdsAutoAdapter(BaseKeywordPlannerAdapter):
    def generate_keyword_ideas(self, request: GoogleAdsKeywordRequest):
        return []

    def get_historical_metrics(self, request: GoogleAdsKeywordRequest):
        return [
            GoogleAdsKeywordMetricResult(
                keyword=kw,
                average_monthly_searches=200,
                competition_level="MEDIUM",
                competition_index=Decimal("50"),
                monthly_volumes=[
                    MonthlySearchVolume(
                        year=2026, month=11, search_period="2026-11", monthly_searches=200
                    )
                ],
                provenance="Mock Google Ads v26",
            )
            for kw in request.keywords
        ]


def test_pdf_and_11_sheet_excel_with_formula_injection_protection(db_session):
    kw = KeywordMaster(
        keyword="=SUM(A1:A10) plots in Chennai",
        normalized_keyword="=sum(a1:a10) plots in chennai",
        category="Residential Plots",
        keyword_type="city_wide",
        is_active=True,
    )
    db_session.add(kw)
    db_session.flush()
    db_session.add(
        KeywordMetric(
            keyword_id=kw.id,
            location_id=None,
            search_period="2026-11",
            average_monthly_searches=500,
            google_reported_avg_searches=500,
            competition_level="LOW",
            competition_index=Decimal("25"),
            currency_code="INR",
            geo_target_constant="geoTargetConstants/1007809",
            source_type=SearchSourceType.GOOGLE_ADS_API.value,
            provenance="mock",
            collected_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    pdf_bytes = generate_consolidated_pdf_bytes(db_session)
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 1000

    xlsx_bytes = generate_management_excel_bytes(db_session)
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert len(wb.sheetnames) == 11
    assert "Executive Summary" in wb.sheetnames
    assert "StepsStone Brand Analysis" in wb.sheetnames
    assert "Source and Methodology" in wb.sheetnames
    # Verify formula injection neutralized with leading apostrophe
    kw_val = wb["Customer Search Demand"].cell(row=2, column=2).value
    assert isinstance(kw_val, str) and kw_val.startswith("'=SUM")


def test_search_schedule_defaults_disabled_and_freshness_check(db_session):
    sched = get_or_init_search_schedule(db_session)
    assert sched.workflow_key == WORKFLOW_KEY_SEARCH
    assert sched.is_enabled is False
    assert sched.is_paused is True
    assert sched.interval_days == 15

    enabled = set_search_schedule_enabled(db_session, enabled=True)
    assert enabled.is_enabled is True
    assert enabled.next_scheduled_at is not None

    paused = set_search_schedule_enabled(db_session, enabled=False)
    assert paused.is_enabled is False
    assert paused.next_scheduled_at is None

    db_session.add(
        KeywordMaster(
            keyword="plots in Porur",
            normalized_keyword="plots in porur",
            category="Residential Plots",
            is_active=True,
        )
    )
    db_session.commit()
    fr = check_monthly_freshness(db_session)
    assert fr["pending_keywords"] == 1
    assert fr["needs_collection"] is True


def test_automation_pipeline_mocked_collect_reports_and_smtp(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.search_intelligence.automation_service.REPORTS_DIR", tmp_path
    )
    db_session.add(
        KeywordMaster(
            keyword="apartments in Tambaram",
            normalized_keyword="apartments in tambaram",
            category="Apartments & Flats",
            is_active=True,
        )
    )
    db_session.commit()

    captured = {}

    def mock_smtp(subject, body, recips, attachments):
        captured["subject"] = subject
        captured["recips"] = recips
        captured["attachments"] = [a[0] for a in attachments]
        return True

    res = run_search_automation_pipeline(
        db_session,
        dry_run=False,
        generate_reports=True,
        send_email=True,
        recipients=["mgmt@stepsstone.in", "bad-email"],
        adapter=MockAdsAutoAdapter(),
        smtp_sender=mock_smtp,
        settings=Settings(),
    )
    assert res.status == "completed"
    assert res.metrics_saved == 1
    assert res.email_status == "sent_mocked"
    assert captured["recips"] == ["mgmt@stepsstone.in"]
    assert "StepsStone | Search Intelligence Report |" in captured["subject"]
    assert len(captured["attachments"]) == 2
    assert validate_email_recipients(["a@b.com", "nope"]) == ["a@b.com"]


def test_phase_e_and_f_mutation_endpoints_require_auth():
    client = TestClient(app)
    assert client.post("/api/v1/search-intelligence/competitors/brands", json={"name": "Test"}).status_code in (401, 503)
    assert client.post("/api/v1/search-intelligence/automation/schedule/enable").status_code in (401, 503)
    assert client.post("/api/v1/search-intelligence/automation/schedule/pause").status_code in (401, 503)
    assert client.post("/api/v1/search-intelligence/automation/run", json={"dry_run": True}).status_code in (401, 503)
