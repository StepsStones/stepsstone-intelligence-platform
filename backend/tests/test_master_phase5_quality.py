"""Phase 5 offline tests: evidence verification, syndication, tender lifecycle, geography & APIs."""

import sys
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.research import get_settings as research_get_settings
from app.core.config import Settings
from app.db.base import Base
from app.db.seed import seed_default_locations
from app.db.session import get_db
from app.main import create_app
from app.models.enums import (
    ChainageConsistencyStatus,
    ClaimRelationship,
    ClaimVerificationOutcome,
    GeographicImpactClassification,
    LifecycleEventType,
    ProjectStatus,
    SourceTier,
    TenderLifecycleStatus,
    VerificationStatus,
)
from app.models.infrastructure import (
    InfrastructureProject,
    InfrastructureSource,
    ProjectLocationMapping,
)
from app.models.research_engine import (
    ProjectEvidenceClaim,
)
from app.services.intelligence.evidence_verification_service import (
    EvidenceVerificationService,
    check_claim_source_relevance,
    classify_source_tier,
)
from app.services.intelligence.lifecycle_change_detector import LifecycleChangeDetector
from app.services.intelligence.location_intelligence import (
    evaluate_project_geography,
    extract_chainage_validation,
)
from app.services.intelligence.report_generator import AdaptiveProjectReportEngine
from app.services.intelligence.report_versioning import persist_versioned_report
from app.services.intelligence.tender_lifecycle_service import (
    TenderLifecycleService,
    TenderUpsertPayload,
)
from app.services.research.extraction_validator import validate_extracted_projects
from app.services.research.web_research_agent import RawDiscoveredProject


@pytest.fixture()
def phase5_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = TestingSession()
    seed_default_locations(db)
    yield db
    db.close()


def test_source_tier_classification_distinguishes_official_portals_from_aggregators_and_news():
    # 1. Official govt document
    ok, dom, tier, official, _ = classify_source_tier(
        "https://www.mospi.gov.in/uploads/FlashReport_October_2026.pdf"
    )
    assert ok and dom == "mospi.gov.in"
    assert tier == SourceTier.OFFICIAL_GOVERNMENT_DOCUMENT.value
    assert official is True

    # 2. Official implementing agency
    ok, dom, tier, official, _ = classify_source_tier(
        "https://chennaimetrorail.org/wp-content/uploads/2026/12/Corrigendum07.pdf"
    )
    assert ok and tier == SourceTier.OFFICIAL_IMPLEMENTING_AGENCY.value and official is True

    # 3. Official government tender portal
    ok, dom, tier, official, _ = classify_source_tier("https://etenders.gov.in/eprocure/app")
    assert ok and tier == SourceTier.GOVERNMENT_TENDER_PORTAL.value and official is True

    # 4. Reputable news publication (never classified as official)
    ok, dom, tier, official, _ = classify_source_tier(
        "https://www.dtnext.in/amp/story/news/chennai/tambaram-chengalpattu-nh-to-get-4-fobs-cctv-cams"
    )
    assert ok and tier == SourceTier.REPUTABLE_NEWS_PUBLICATION.value and official is False

    # 5. Secondary tender aggregator (never classified as official government tender portal!)
    ok, dom, tier, official, sub = classify_source_tier(
        "https://tenderkart.in/tender/0962815f-3c08-4c4b-a601-0a023d977941"
    )
    assert ok and tier == SourceTier.OTHER_SECONDARY_SOURCE.value and official is False
    assert sub == "tender_aggregator_not_official"

    # 6. Blocked/invalid source
    ok, _, tier, official, _ = classify_source_tier("https://example.com/fake-tender")
    assert ok is False and tier == SourceTier.UNVERIFIED_OR_UNAVAILABLE.value and official is False


def test_single_news_source_never_promoted_to_verified_on_extraction():
    rep = validate_extracted_projects(
        [
            RawDiscoveredProject(
                project_name="Four NH-32 pedestrian overbridges",
                category="National & State Highway",
                announcing_authority="NHAI",
                status="proposed",
                relevant_location="Urapakkam and Guduvanchery",
                source_title="Tambaram-Chengalpattu NH to get 4 FOBs, CCTV cams",
                source_url="https://www.dtnext.in/news/chennai/tambaram-chengalpattu-nh-to-get-4-fobs-cctv-cams",
                is_verified_source=True,
            )
        ]
    )
    assert len(rep.valid_projects) == 1
    assert rep.valid_projects[0].is_official is False
    assert rep.valid_projects[0].verification_status == VerificationStatus.PARTIALLY_VERIFIED.value


def test_syndicated_news_deduplication_and_claim_level_audit(phase5_db: Session):
    proj = InfrastructureProject(
        project_name="Four NH-32 pedestrian overbridges, including Maraimalai Nagar Ford junction",
        normalized_name="four nh 32 pedestrian overbridges",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.VERIFIED.value,  # intentionally over-verified stored state
        announcing_authority="National Highways Authority of India",
        primary_location="Urapakkam, Guduvanchery and Maraimalai Nagar on NH-32",
        district="Chengalpattu",
        dedup_fingerprint="p45_test_fp_1",
    )
    phase5_db.add(proj)
    phase5_db.flush()

    # Original DT Next report + 2 downstream rewrites echoing the same 11.38 Cr / 4 FOBs facts
    s1 = InfrastructureSource(
        project_id=proj.id,
        source_title="Tambaram-Chengalpattu NH to get 4 FOBs, CCTV cams",
        source_url="https://www.dtnext.in/news/chennai/tambaram-chengalpattu-nh-to-get-4-fobs-cctv-cams",
        source_domain="dtnext.in",
        source_type="news",
        is_official=False,
        published_date=date(2026, 8, 15),
        supporting_evidence="Rs 11.38-crore project for four lift-equipped FOBs at Urapakkam Sivan Temple, Guduvanchery EB office & railway station, MM Nagar Ford Junction.",
    )
    s2 = InfrastructureSource(
        project_id=proj.id,
        source_title="Tambaram-Chengalpattu NH-32 to Get 4 Foot Overbridges With Lifts and CCTV",
        source_url="https://tamil.oneindia.com/news/chennai/tambaram-chengalpattu-nh-32-to-get-4-new-foot-overbridges-824131.html",
        source_domain="tamil.oneindia.com",
        source_type="other",
        is_official=False,
        published_date=date(2026, 8, 16),
        supporting_evidence="Rs 11.38 crore NHAI plan for 4 FOBs with lifts and CCTV at Urapakkam Sivan Temple, Guduvanchery EB office, Guduvanchery railway station and MM Nagar Ford Junction.",
    )
    s3 = InfrastructureSource(
        project_id=proj.id,
        source_title="Tambaram-Chengalpattu NH-32 4 Foot Overbridges Lifts CCTV",
        source_url="https://www.livechennai.com/detailnews.asp?catid=60&newsid=82310",
        source_domain="livechennai.com",
        source_type="other",
        is_official=False,
        published_date=date(2026, 8, 15),
        supporting_evidence="Rs 11.38-crore 4 FOBs with lifts and ATMS CCTV at Urapakkam Sivan Temple, Guduvanchery EB office, railway station and Ford Junction.",
    )
    phase5_db.add_all([s1, s2, s3])
    phase5_db.flush()

    c1 = ProjectEvidenceClaim(
        project_id=proj.id,
        source_id=s1.id,
        claim_category="budget",
        claim_text="Estimated cost is Rs 11.38 crore",
        extracted_value="Rs 11.38 crore",
        source_organization="DT Next",
        source_url=s1.source_url,
        publication_date=date(2026, 8, 15),
        supporting_evidence="The Rs 11.38-crore project has several safety features.",
        is_conflicting=False,
    )
    # Claim whose excerpt does NOT match extracted numeric value -> must stay unverified!
    c_irrelevant = ProjectEvidenceClaim(
        project_id=proj.id,
        source_id=s1.id,
        claim_category="timeline",
        claim_text="Completion deadline is December 2028",
        extracted_value="December 2028",
        source_organization="DT Next",
        source_url=s1.source_url,
        supporting_evidence="Road safety infrastructure will include guard rails.",
        is_conflicting=False,
    )
    # Conflicting status/tender claim retained explicitly
    c_conflict = ProjectEvidenceClaim(
        project_id=proj.id,
        source_id=s2.id,
        claim_category="status",
        claim_text="CPPP mirror lists tender as Cancelled on 6 Nov 2026 whereas news reports say planned.",
        extracted_value="Cancelled vs proposed",
        source_organization="Secondary Mirror",
        source_url=s2.source_url,
        supporting_evidence="Bid annulled on 6 Nov 2026 due to administrative reasons.",
        is_conflicting=True,
        conflict_explanation="News describes upcoming construction while tender annulled on 6 Nov 2026.",
    )
    phase5_db.add_all([c1, c_irrelevant, c_conflict])
    phase5_db.flush()

    supports_ok, _ = check_claim_source_relevance(
        claim_text=c1.claim_text,
        claim_category=c1.claim_category,
        extracted_value=c1.extracted_value,
        supporting_evidence=c1.supporting_evidence,
        source_title=s1.source_title,
    )
    assert supports_ok is True
    supports_bad, _ = check_claim_source_relevance(
        claim_text=c_irrelevant.claim_text,
        claim_category=c_irrelevant.claim_category,
        extracted_value=c_irrelevant.extracted_value,
        supporting_evidence=c_irrelevant.supporting_evidence,
        source_title=s1.source_title,
    )
    assert supports_bad is False

    audit = EvidenceVerificationService().audit_project(
        project=proj,
        sources=[s1, s2, s3],
        claims=[c1, c_irrelevant, c_conflict],
    )
    assert audit.official_sources_count == 0
    assert audit.independent_news_count == 1
    assert audit.syndicated_news_count == 2  # s2 and s3 detected as copies of s1!
    assert audit.conflicting_claims_count == 1
    assert audit.status_discrepancy_detected is True
    assert audit.recommended_verification_status == VerificationStatus.PARTIALLY_VERIFIED.value
    assert "not the probability of project completion" in audit.disclaimer.lower()

    outcomes = {ec.claim_id: ec for ec in audit.evaluated_claims}
    assert outcomes[c1.id].verification_outcome == ClaimVerificationOutcome.SINGLE_SECONDARY_REPORT.value
    assert outcomes[c_irrelevant.id].verification_outcome == ClaimVerificationOutcome.UNVERIFIED_UNAVAILABLE.value
    assert outcomes[c_conflict.id].verification_outcome == ClaimVerificationOutcome.CONFLICTING.value
    assert outcomes[c_conflict.id].relationship_type == ClaimRelationship.CONTRADICTING.value


def test_tender_lifecycle_cancellation_retender_and_project_status_separation(phase5_db: Session):
    proj = InfrastructureProject(
        project_name="Four NH-32 pedestrian overbridges",
        normalized_name="four nh 32 pedestrian overbridges",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        dedup_fingerprint="tender_sep_fp",
    )
    phase5_db.add(proj)
    phase5_db.flush()

    svc = TenderLifecycleService()
    # 1. Published
    t1 = svc.record_or_update_tender(
        phase5_db,
        project_id=proj.id,
        payload=TenderUpsertPayload(
            tender_id="2026_NHAI_286579_1",
            tender_reference_number="NHAI/ROC/NH-32/FOB/26-27/269",
            tender_title="Construction of FOBs with Lift Facility at 4 Locations Km 19.200 to Km 41.500",
            issuing_authority="Regional Officer, NHAI Chennai",
            portal_name="CPPP eProcure",
            portal_url="https://etenders.gov.in/#/",
            tender_status=TenderLifecycleStatus.PUBLISHED.value,
            publication_date=date(2026, 8, 4),
            bid_submission_deadline=date(2026, 9, 4),
            tender_value="₹11.38 crore",
            source_evidence_url="https://tenderkart.in/tender/0962815f-3c08-4c4b-a601-0a023d977941",
        ),
    )
    assert t1.tender_status == TenderLifecycleStatus.PUBLISHED.value
    assert t1.source_tier == SourceTier.OTHER_SECONDARY_SOURCE.value

    # 2. Cancelled / Annulled — MUST NOT cancel underlying project!
    t1_cancelled = svc.record_or_update_tender(
        phase5_db,
        project_id=proj.id,
        payload=TenderUpsertPayload(
            tender_id="2026_NHAI_286579_1",
            tender_title=t1.tender_title,
            tender_status=TenderLifecycleStatus.ANNULLED.value,
            cancellation_date=date(2026, 11, 6),
            cancellation_reason="Bid annulled per Clause 2.16.1 ITB due to administrative reasons.",
            source_evidence_url="https://etenders.gov.in/eprocure/cancelled_1.pdf",
        ),
    )
    phase5_db.refresh(proj)
    assert t1_cancelled.tender_status == TenderLifecycleStatus.ANNULLED.value
    assert proj.status == ProjectStatus.PROPOSED.value  # Strict separation preserved!

    # 3. Re-tendered linked cleanly to parent tender
    parent, child = svc.register_retender(
        phase5_db,
        parent_tender_id_pk=t1.id,
        new_tender_payload=TenderUpsertPayload(
            tender_id="2027_NHAI_NEW_001",
            tender_title="Re-tender: Construction of 4 FOBs with Lift Facility on NH-32",
            tender_status=TenderLifecycleStatus.PUBLISHED.value,
            publication_date=date(2027, 1, 15),
            source_evidence_url="https://etenders.gov.in/eprocure/app",
        ),
    )
    phase5_db.commit()
    assert parent.tender_status == TenderLifecycleStatus.RE_TENDERED.value
    assert child.parent_tender_record_id == parent.id
    assert len(parent.history) >= 3
    events = LifecycleChangeDetector().list_project_events(phase5_db, proj.id)
    evt_types = {e.event_type for e in events}
    assert LifecycleEventType.TENDER_PUBLICATION.value in evt_types
    assert LifecycleEventType.TENDER_CANCELLATION.value in evt_types


def test_geographic_word_boundary_district_guard_and_chainage_mismatch(phase5_db: Session):
    # A. Reproduce real Bug on Project #42: 'Thiruporur' MUST NOT match 'Porur',
    # and 'district=Chengalpattu' MUST NOT classify Chengalpattu town as Direct Scope!
    p42 = InfrastructureProject(
        project_name="Mamallan drinking-water reservoir, Kovalam sub-basin",
        normalized_name="mamallan reservoir",
        category="Government Development Project",
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        primary_location="Kovalam sub-basin, Thiruporur and Thirukazhukundram taluks",
        district="Chengalpattu",
        description="Water reservoir serving Siruseri, Kelambakkam and Mamallapuram.",
        dedup_fingerprint="p42_geo_fp",
    )
    geo42 = evaluate_project_geography(phase5_db, project=p42)
    by42 = {m.location_name: m for m in geo42.all_12_classifications}

    assert by42["Porur"].impact_classification == GeographicImpactClassification.NO_ESTABLISHED_RELATIONSHIP.value
    assert by42["Chengalpattu"].impact_classification == GeographicImpactClassification.NEARBY_UNCONFIRMED.value
    assert "broad_district_match_downgraded" in (by42["Chengalpattu"].validation_rules_applied or [])
    assert by42["ECR"].coordinates_verified is False  # never fabricate project coordinates

    # B. Chainage validation on NH-32 tender range Km 19.200 to Km 41.500 vs Chengalpattu & Maraimalai Nagar
    ch_res = extract_chainage_validation(
        "four fobs on tambaram to chengalpattu section of nh-32 near urapakkam, guduvanchery, maraimalai nagar",
        {"tambaram", "guduvanchery", "maraimalai nagar", "chengalpattu"},
        tender_texts=["Construction of FOBs at 4 Locations between Km 19.200 to Km 41.500 on NH-32"],
    )
    assert ch_res.chainage_range == "Km 19.200 to Km 41.500"
    assert ch_res.consistency_status == ChainageConsistencyStatus.MISMATCH_FLAGGED.value
    assert "chengalpattu" in ch_res.flagged_locations
    assert "maraimalai nagar" in ch_res.flagged_locations


def test_offline_report_generation_versioning_and_five_buckets(phase5_db: Session):
    proj = InfrastructureProject(
        project_name="Sample Phase 5 Highway Upgrade",
        normalized_name="sample phase 5 highway upgrade",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        announcing_authority="NHAI",
        primary_location="Guduvanchery NH-32",
        dedup_fingerprint="p5_rep_fp",
    )
    phase5_db.add(proj)
    phase5_db.flush()

    engine = AdaptiveProjectReportEngine()
    rep1 = engine.generate_report(phase5_db, project_id=proj.id, use_ai=False)
    a1 = persist_versioned_report(phase5_db, project_id=proj.id, report=rep1)

    rep2 = engine.generate_report(phase5_db, project_id=proj.id, use_ai=False)
    a2 = persist_versioned_report(phase5_db, project_id=proj.id, report=rep2)
    phase5_db.refresh(a1)

    assert a1.version_number == 1 and a1.is_latest is False
    assert a2.version_number == 2 and a2.is_latest is True
    buckets = a2.report_metadata.get("report_buckets", {})
    assert "VERIFIED_FACTS" in buckets
    assert "UNVERIFIED_INFORMATION" in buckets
    assert "CONFLICTING_EVIDENCE" in buckets
    assert "AI_OR_DETERMINISTIC_ASSESSMENTS" in buckets
    assert "MISSING_INFORMATION" in buckets
    assert "project_verification_summary" in a2.report_metadata
    assert "tender_lifecycle_summary" in a2.report_metadata
    assert "geographic_validation" in a2.report_metadata


def test_phase5_api_filtering_auth_control_centre_and_zero_openai_calls(phase5_db: Session, monkeypatch):
    # Guarantee ZERO OpenAI outbound calls can occur during API & filter verification
    def _fail_openai(*args, **kwargs):
        raise AssertionError("Paid OpenAI API call attempted in Phase 5 offline test!")

    monkeypatch.setattr("openai.OpenAI", _fail_openai)

    p1 = InfrastructureProject(
        project_name="Cancelled Tender NH-32 Overbridges",
        normalized_name="cancelled tender nh 32 overbridges",
        category="National & State Highway",
        status=ProjectStatus.PROPOSED.value,
        verification_status=VerificationStatus.PARTIALLY_VERIFIED.value,
        primary_location="Guduvanchery",
        dedup_fingerprint="api_p1",
    )
    p2 = InfrastructureProject(
        project_name="Active Metro Corridor Project",
        normalized_name="active metro corridor project",
        category="Metro Rail",
        status=ProjectStatus.ONGOING.value,
        verification_status=VerificationStatus.VERIFIED.value,
        primary_location="Poonamallee",
        dedup_fingerprint="api_p2",
    )
    phase5_db.add_all([p1, p2])
    phase5_db.flush()

    loc_gudu = phase5_db.scalar(select(Base.metadata.tables["monitored_locations"].c.id))
    assert loc_gudu is not None
    phase5_db.add(
        ProjectLocationMapping(
            project_id=p1.id,
            location_id=int(loc_gudu),
            relevance_type="direct",
            impact_classification=GeographicImpactClassification.DIRECT_SCOPE.value,
        )
    )
    phase5_db.commit()

    test_settings = Settings(openai_api_key="", n8n_webhook_secret="phase5-test-secret-key")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: phase5_db
    app.dependency_overrides[research_get_settings] = lambda: test_settings
    from app.api.routes.projects import get_settings as proj_get_settings

    app.dependency_overrides[proj_get_settings] = lambda: test_settings
    client = TestClient(app)

    # 1. Unauthorized tender POST rejected cleanly (401)
    unauth = client.post(
        f"/api/v1/projects/{p1.id}/tenders",
        json={"tender_title": "Should Fail Without Secret", "tender_status": "Published"},
    )
    assert unauth.status_code == 401

    # 2. Authorized tender POST succeeds with Cancelled status while keeping project 'proposed'
    auth_ok = client.post(
        f"/api/v1/projects/{p1.id}/tenders",
        headers={"X-N8N-Webhook-Secret": "phase5-test-secret-key"},
        json={
            "tender_id": "2026_NHAI_286579_1",
            "tender_title": "Four FOBs between Km 19.200 to Km 41.500",
            "tender_status": "Cancelled",
            "cancellation_date": "2026-11-06",
            "cancellation_reason": "Administrative reasons",
            "source_evidence_url": "https://tenderkart.in/tender/0962815f-3c08-4c4b-a601-0a023d977941",
        },
    )
    assert auth_ok.status_code == 201
    assert auth_ok.json()["tender_status"] == "Cancelled"

    # 3. Filter projects by tender_status=Cancelled and geographic_impact=Direct Scope
    filtered = client.get(
        "/api/v1/projects",
        params={"tender_status": "Cancelled", "geographic_impact": "Direct Scope"},
    )
    assert filtered.status_code == 200
    items = filtered.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == p1.id
    assert items[0]["status"] == "proposed"
    assert items[0]["latest_tender_status"] == "Cancelled"
    assert items[0]["has_cancelled_tender"] is True

    # 4. Read-only endpoints: audit, tenders, lifecycle-events, control-centre
    assert client.get(f"/api/v1/projects/{p1.id}/verification-audit").status_code == 200
    assert len(client.get(f"/api/v1/projects/{p1.id}/tenders").json()) == 1
    assert len(client.get(f"/api/v1/projects/{p1.id}/lifecycle-events").json()) >= 1
    cc = client.get("/api/v1/research/control-centre")
    assert cc.status_code == 200
    cc_data = cc.json()
    assert cc_data["cancelled_tenders_count"] == 1
    assert "evidence_verification_coverage_pct" in cc_data
    assert "python_version" not in cc_data  # no internal leaks
    assert sys.version_info >= (3, 10)
