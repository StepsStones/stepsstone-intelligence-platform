"""Phase 3 verification tests: FastAPI REST endpoints, pagination, filtering, and error handling."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)
from app.models.enums import ConfidenceLevel, ProjectStatus, VerificationStatus


@pytest.fixture()
def api_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db

    with TestingSession() as db:
        seed_default_locations(db)
        loc_omr = db.query(MonitoredLocation).filter_by(name="OMR").one()
        loc_sri = db.query(MonitoredLocation).filter_by(name="Sriperumbudur").one()

        run = ResearchRun(
            trigger_type="manual",
            status="completed",
            target_locations=["OMR", "Sriperumbudur"],
            model_used="test-model",
            projects_discovered=2,
            projects_created=2,
        )
        db.add(run)
        db.flush()

        p1 = InfrastructureProject(
            project_name="Chennai Metro Phase 2 Corridor 3 (OMR)",
            normalized_name="chennai metro phase 2 corridor 3 (omr)",
            category="Metro Rail",
            description="Elevated and underground metro corridor serving OMR.",
            announcing_authority="CMRL",
            normalized_authority="cmrl",
            announcement_date=date(2024, 11, 10),
            status=ProjectStatus.ONGOING.value,
            primary_location="OMR",
            district="Chennai",
            verification_status=VerificationStatus.VERIFIED.value,
            dedup_fingerprint="fp-omr-1",
            latest_research_run_id=run.id,
        )
        p2 = InfrastructureProject(
            project_name="Parandur Greenfield Airport Access Highway",
            normalized_name="parandur greenfield airport access highway",
            category="National & State Highway",
            description="Proposed highway link serving Sriperumbudur corridor.",
            announcing_authority="NHAI",
            normalized_authority="nhai",
            announcement_date=date(2025, 2, 14),
            status=ProjectStatus.AWAITING_APPROVAL.value,
            primary_location="Sriperumbudur",
            district="Kanchipuram",
            verification_status=VerificationStatus.UNVERIFIED.value,
            dedup_fingerprint="fp-sri-2",
            latest_research_run_id=run.id,
        )
        db.add_all([p1, p2])
        db.flush()

        db.add(
            InfrastructureSource(
                project_id=p1.id,
                research_run_id=run.id,
                source_title="CMRL Status Update",
                source_url="https://chennaimetrorail.org/corridor3",
                source_domain="chennaimetrorail.org",
                is_official=True,
            )
        )
        db.add_all(
            [
                ProjectLocationMapping(project_id=p1.id, location_id=loc_omr.id, relevance_type="direct"),
                ProjectLocationMapping(project_id=p2.id, location_id=loc_sri.id, relevance_type="nearby"),
            ]
        )
        db.add(
            AIAnalysis(
                project_id=p1.id,
                research_run_id=run.id,
                executive_summary="OMR metro progresses steadily.",
                infrastructure_details="Corridor 3 spans Sholinganallur to Siruseri.",
                geographic_relevance="Direct OMR connectivity.",
                connectivity_benefits="Reduces OMR road congestion.",
                real_estate_opportunities="Improves transit access for IT parks.",
                risks_and_limitations="Construction timelines may shift.",
                recommended_monitoring_action="Review CMRL monthly progress reports.",
                confidence_level=ConfidenceLevel.HIGH.value,
                confidence_score=0.9,
            )
        )
        db.commit()

    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_locations_crud(api_client: TestClient):
    res = api_client.get("/api/v1/locations")
    assert res.status_code == 200
    assert len(res.json()) == 12

    create_res = api_client.post(
        "/api/v1/locations",
        json={"name": "Parandur", "district": "Kanchipuram", "corridor": "West Growth Belt", "priority": 1},
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["name"] == "Parandur"

    dup_res = api_client.post("/api/v1/locations", json={"name": "parandur"})
    assert dup_res.status_code == 409

    patch_res = api_client.patch(f"/api/v1/locations/{created['id']}", json={"is_active": False})
    assert patch_res.status_code == 200
    assert patch_res.json()["is_active"] is False


def test_projects_search_filter_summary_and_detail(api_client: TestClient):
    summary = api_client.get("/api/v1/projects/summary").json()
    assert summary["total_projects"] == 2
    assert summary["ongoing_projects"] == 1
    assert summary["awaiting_approval_projects"] == 1
    assert summary["verified_projects"] == 1

    filtered = api_client.get("/api/v1/projects", params={"location": "OMR", "status": "ongoing"}).json()
    assert filtered["total"] == 1
    project_id = filtered["items"][0]["id"]

    detail = api_client.get(f"/api/v1/projects/{project_id}").json()
    assert detail["project_name"] == "Chennai Metro Phase 2 Corridor 3 (OMR)"
    assert len(detail["sources"]) == 1
    assert detail["latest_ai_analysis"]["confidence_level"] == "high"

    analyses = api_client.get(f"/api/v1/projects/{project_id}/analysis").json()
    assert len(analyses) == 1

    missing = api_client.get("/api/v1/projects/99999")
    assert missing.status_code == 404


def test_research_history_and_latest(api_client: TestClient):
    runs = api_client.get("/api/v1/research/runs").json()
    assert len(runs) == 1
    latest = api_client.get("/api/v1/research/latest").json()
    assert latest["latest_run"]["id"] == runs[0]["id"]
    assert len(latest["projects"]) == 2
