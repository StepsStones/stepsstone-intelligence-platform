"""Phase 5.1 offline tests verifying Fixes 1, 2, and 3 without outbound OpenAI calls."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.projects import get_settings as proj_get_settings
from app.api.routes.research import get_settings as research_get_settings
from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models.enums import (
    GeographicImpactClassification,
    ProjectStatus,
    ResearchRunStatus,
    TenderLifecycleStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    MonitoredLocation,
    ProjectLocationMapping,
    ResearchRun,
)


@pytest.fixture()
def phase51_client(monkeypatch):
    def _block_openai(*args, **kwargs):
        raise AssertionError("Outbound OpenAI call attempted during Phase 5.1 offline tests!")

    monkeypatch.setattr("openai.OpenAI", _block_openai)

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    seed_default_locations(db)

    test_settings = Settings(openai_api_key="", n8n_webhook_secret="phase51-secret-key")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[proj_get_settings] = lambda: test_settings
    app.dependency_overrides[research_get_settings] = lambda: test_settings
    client = TestClient(app)
    yield client, db
    db.close()


def test_fix1_empty_tender_unverified_lead_and_verified_tender_separation(phase51_client):
    client, db = phase51_client
    proj = InfrastructureProject(
        project_name="Four NH-32 pedestrian overbridges",
        normalized_name="four nh 32 pedestrian overbridges",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        primary_location="Urapakkam, Guduvanchery and Maraimalai Nagar on NH-32",
        dedup_fingerprint="p51_fix1_proj",
    )
    db.add(proj)
    db.commit()

    # 1. Empty tender history state preserves project status='proposed' & clean empty markers
    detail0 = client.get(f"/api/v1/projects/{proj.id}").json()
    assert detail0["status"] == "proposed"
    assert detail0["tenders"] == []
    assert detail0["latest_tender_status"] == "Not Published"
    assert detail0["verified_official_tenders_count"] == 0
    assert detail0["unverified_secondary_leads_count"] == 0

    # 2. Secondary aggregator lead is clearly flagged as unverified lead, NOT official fact
    headers = {"X-N8N-Webhook-Secret": "phase51-secret-key"}
    lead_res = client.post(
        f"/api/v1/projects/{proj.id}/tenders",
        headers=headers,
        json={
            "tender_id": "2026_NHAI_286579_1",
            "tender_title": "4 NH-32 FOBs Km 19.200 to Km 41.500",
            "tender_status": TenderLifecycleStatus.CANCELLED.value,
            "cancellation_date": "2026-11-06",
            "cancellation_reason": "Administrative reasons (aggregator lead)",
            "source_evidence_url": "https://tenderkart.in/tender/0962815f-3c08-4c4b-a601-0a023d977941",
        },
    )
    assert lead_res.status_code == 201
    detail1 = client.get(f"/api/v1/projects/{proj.id}").json()
    assert detail1["status"] == "proposed"  # project status stays independent!
    assert detail1["latest_tender_status"] == "Cancelled"
    assert detail1["verified_official_tenders_count"] == 0
    assert detail1["unverified_secondary_leads_count"] == 1
    assert detail1["tenders"][0]["is_official_tender_record"] is False
    assert detail1["tenders"][0]["is_unverified_lead"] is True

    # 3. Official government tender portal confirmation upgrades tender record cleanly
    off_res = client.post(
        f"/api/v1/projects/{proj.id}/tenders",
        headers=headers,
        json={
            "tender_id": "2026_NHAI_286579_1_OFF",
            "tender_title": "Official eProcure Notice for NH-32 FOBs",
            "tender_status": TenderLifecycleStatus.PUBLISHED.value,
            "publication_date": "2026-08-04",
            "source_evidence_url": "https://etenders.gov.in/eprocure/app",
        },
    )
    assert off_res.status_code == 201
    detail2 = client.get(f"/api/v1/projects/{proj.id}").json()
    assert detail2["status"] == "proposed"
    assert detail2["verified_official_tenders_count"] == 1
    assert detail2["unverified_secondary_leads_count"] == 1
    by_tid = {t["tender_id"]: t for t in detail2["tenders"]}
    assert by_tid["2026_NHAI_286579_1_OFF"]["is_official_tender_record"] is True
    assert by_tid["2026_NHAI_286579_1_OFF"]["is_unverified_lead"] is False


def test_fix2_geographic_impact_exact_matching_legacy_compat_and_pagination(phase51_client):
    client, db = phase51_client
    locs = {
        loc.name: loc.id
        for loc in db.scalars(select(MonitoredLocation)).all()
    }

    p_direct = InfrastructureProject(
        project_name="Proj Exact Direct",
        normalized_name="proj exact direct",
        category="Metro Rail",
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="geo_direct",
    )
    p_corridor = InfrastructureProject(
        project_name="Proj Indirect Corridor",
        normalized_name="proj indirect corridor",
        category="Metro Rail",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        dedup_fingerprint="geo_corridor",
    )
    p_confirmed = InfrastructureProject(
        project_name="Proj Nearby Confirmed",
        normalized_name="proj nearby confirmed",
        category="National & State Highway",
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="geo_confirmed",
    )
    p_unconfirmed = InfrastructureProject(
        project_name="Proj Nearby Unconfirmed",
        normalized_name="proj nearby unconfirmed",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        dedup_fingerprint="geo_unconfirmed",
    )
    p_none = InfrastructureProject(
        project_name="Proj No Established Relation",
        normalized_name="proj no established relation",
        category="Water Supply & Infrastructure",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.UNVERIFIED.value,
        dedup_fingerprint="geo_none",
    )
    p_legacy = InfrastructureProject(
        project_name="Proj Legacy Direct And Nearby",
        normalized_name="proj legacy direct and nearby",
        category="Road Expansion & Flyover",
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.VERIFIED.value,
        dedup_fingerprint="geo_legacy",
    )
    db.add_all([p_direct, p_corridor, p_confirmed, p_unconfirmed, p_none, p_legacy])
    db.flush()

    db.add_all(
        [
            ProjectLocationMapping(
                project_id=p_direct.id,
                location_id=locs["Porur"],
                relevance_type="direct",
                impact_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
            ),
            ProjectLocationMapping(
                project_id=p_corridor.id,
                location_id=locs["OMR"],
                relevance_type="corridor",
                impact_classification=GeographicImpactClassification.INDIRECT_CORRIDOR.value,
            ),
            ProjectLocationMapping(
                project_id=p_confirmed.id,
                location_id=locs["Sriperumbudur"],
                relevance_type="nearby",
                impact_classification=GeographicImpactClassification.NEARBY_CONFIRMED.value,
            ),
            ProjectLocationMapping(
                project_id=p_unconfirmed.id,
                location_id=locs["Oragadam"],
                relevance_type="nearby",
                impact_classification=GeographicImpactClassification.NEARBY_UNCONFIRMED.value,
            ),
            # Legacy pre-Phase-2 mappings (impact_classification IS NULL)
            ProjectLocationMapping(
                project_id=p_legacy.id,
                location_id=locs["Tambaram"],
                relevance_type="direct",
                impact_classification=None,
            ),
            ProjectLocationMapping(
                project_id=p_legacy.id,
                location_id=locs["ECR"],
                relevance_type="nearby",
                impact_classification=None,
            ),
        ]
    )
    db.commit()

    def _ids(params: dict) -> set[int]:
        r = client.get("/api/v1/projects", params=params)
        assert r.status_code == 200
        return {item["id"] for item in r.json()["items"]}

    # 1. Indirect Corridor Association MUST NOT match legacy 'direct' via substring bug!
    assert _ids({"geographic_impact": "Indirect Corridor Association"}) == {p_corridor.id}

    # 2. Direct Scope matches explicit Direct Scope + legacy 'direct'
    assert _ids({"geographic_impact": "Direct Scope"}) == {p_direct.id, p_legacy.id}

    # 3. Nearby – Confirmed MUST NOT match legacy unconfirmed 'nearby'!
    assert _ids({"geographic_impact": "Nearby – Confirmed"}) == {p_confirmed.id}

    # 4. Nearby – Unconfirmed matches explicit Nearby – Unconfirmed + legacy 'nearby'
    assert _ids({"geographic_impact": "Nearby – Unconfirmed"}) == {p_unconfirmed.id, p_legacy.id}

    # 5. No Established Relationship matches unmapped p_none only
    assert _ids({"geographic_impact": "No Established Relationship"}) == {p_none.id}

    # 6. Combined location + geographic_impact matches on the same mapping row
    assert _ids({"location": "ECR", "geographic_impact": "Direct Scope"}) == set()
    assert _ids({"location": "Tambaram", "geographic_impact": "Direct Scope"}) == {p_legacy.id}

    # 7. Pagination & reset preserve full 6 projects
    all_page1 = client.get("/api/v1/projects", params={"page": 1, "page_size": 4}).json()
    all_page2 = client.get("/api/v1/projects", params={"page": 2, "page_size": 4}).json()
    assert all_page1["total"] == 6 and len(all_page1["items"]) == 4
    assert len(all_page2["items"]) == 2

    # 8. Invalid filter rejected cleanly without substring fallback
    bad = client.get("/api/v1/projects", params={"geographic_impact": "unknown_tier"})
    assert bad.status_code == 422


def test_fix3_control_centre_preserves_null_tokens_vs_zero_and_exposes_geo_summary(phase51_client):
    client, db = phase51_client
    proj = InfrastructureProject(
        project_name="NH-32 Corridor Check",
        normalized_name="nh 32 corridor check",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        primary_location="Chengalpattu",
        description="Proposed bridges between Km 19.200 to Km 41.500",
        dedup_fingerprint="p51_fix3_proj",
    )
    db.add(proj)
    db.flush()
    chengalpattu_id = db.scalar(
        select(MonitoredLocation.id).where(MonitoredLocation.name == "Chengalpattu")
    )
    assert chengalpattu_id is not None
    db.add(
        ProjectLocationMapping(
            project_id=proj.id,
            location_id=chengalpattu_id,
            relevance_type="direct",
            coordinates_verified=False,
        )
    )
    # Run with SQL NULL tokens -> must serialize as None/null, NEVER 0!
    run_null = ResearchRun(
        trigger_type="manual",
        status=ResearchRunStatus.FAILED.value,
        model_used="gpt-6.2-astra",
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        error_category="validation_error",
        error_message="Mocked truncated output failure",
    )
    db.add(run_null)
    db.commit()

    cc_null = client.get("/api/v1/research/control-centre")
    assert cc_null.status_code == 200
    d1 = cc_null.json()
    assert d1["total_input_tokens"] is None
    assert d1["total_output_tokens"] is None
    assert d1["total_tokens"] is None
    assert d1["token_usage_available"] is False
    assert d1["estimated_cost_usd"] is None
    assert d1["projects_with_direct_scope"] == 1
    assert d1["projects_with_unverified_coordinates"] == 1
    assert d1["chainage_mismatch_projects_count"] == 1
    assert len(d1["recent_errors"]) == 1

    # Add a run recording genuine 0 tokens -> distinguishes real 0 usage from unavailable NULL!
    run_zero = ResearchRun(
        trigger_type="manual",
        status=ResearchRunStatus.COMPLETED.value,
        model_used="deterministic-fallback",
        input_tokens=0,
        output_tokens=0,
        total_tokens=0,
    )
    db.add(run_zero)
    db.commit()

    d2 = client.get("/api/v1/research/control-centre").json()
    assert d2["token_usage_available"] is True
    assert d2["total_input_tokens"] == 0
    assert d2["total_output_tokens"] == 0
    assert d2["total_tokens"] == 0
    assert d2["estimated_cost_usd"] is None
    assert date.today().year >= 2026
