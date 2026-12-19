"""Phase 5 verification tests: extraction normalization, null handling, and source verification."""

from datetime import date

from app.models.enums import InfrastructureCategory, ProjectStatus, VerificationStatus
from app.services.research.extraction_validator import (
    classify_source_url,
    parse_optional_date,
    validate_extracted_projects,
)
from app.services.research.openai_client import CitedSource
from app.services.research.web_research_agent import RawDiscoveredProject


def test_parse_optional_date_rejects_partial_or_placeholder_dates():
    assert parse_optional_date("2025-03-15") == date(2025, 3, 15)
    assert parse_optional_date("15-03-2025") == date(2025, 3, 15)
    assert parse_optional_date("2025") is None
    assert parse_optional_date("N/A") is None
    assert parse_optional_date(None) is None


def test_source_url_classification_and_rejection():
    ok, dom, stype, official = classify_source_url("https://chennaimetrorail.org/press-release")
    assert ok is True and dom == "chennaimetrorail.org" and stype == "statutory_body" and official is True

    ok, dom, stype, official = classify_source_url("https://www.thehindu.com/news/cities/chennai/test")
    assert ok is True and dom == "thehindu.com" and stype == "news" and official is False

    ok, _, _, _ = classify_source_url("https://example.com/fake")
    assert ok is False


def test_validate_extracted_projects_preserves_nulls_and_rejects_invalid():
    raw_items = [
        RawDiscoveredProject(
            project_name="Poonamallee - Parandur Metro Corridor",
            category="metro",
            description="Extension corridor proposed towards Parandur.",
            announcing_authority="CMRL",
            announcement_date="2025-01-20",
            expected_completion_date="Not available",
            status="Awaiting Approval",
            estimated_cost="unknown",
            relevant_location="Poonamallee",
            district="Tiruvallur",
            nearby_growth_corridors=["Sriperumbudur", "Kattupakkam", "sriperumbudur"],
            possible_real_estate_impact="Property prices will increase around stations.",
            source_title="CMRL Corridor Update",
            source_url="https://chennaimetrorail.org/parandur-dpr",
            is_verified_source=True,
        ),
        RawDiscoveredProject(
            project_name="Unverified Blog Rumor Road",
            category="road",
            status="proposed",
            relevant_location="ECR",
            source_url="https://randomblog.in/rumor",
            is_verified_source=False,
        ),
        RawDiscoveredProject(
            project_name="Fake Example Project",
            category="road",
            status="new",
            source_url="https://example.com/made-up",
        ),
    ]

    report = validate_extracted_projects(
        raw_items,
        citations=[CitedSource(url="https://chennaimetrorail.org/parandur-dpr")],
    )
    assert report.rejected_count == 1
    assert len(report.valid_projects) == 2

    first = report.valid_projects[0]
    assert first.category == InfrastructureCategory.METRO_RAIL.value
    assert first.status == ProjectStatus.AWAITING_APPROVAL.value
    assert first.expected_completion_date is None
    assert first.estimated_cost is None
    assert first.nearby_growth_corridors == ["Sriperumbudur", "Kattupakkam"]
    assert "will increase" not in (first.real_estate_impact or "").lower()
    assert first.verification_status == VerificationStatus.VERIFIED.value

    second = report.valid_projects[1]
    assert second.verification_status == VerificationStatus.UNVERIFIED.value
