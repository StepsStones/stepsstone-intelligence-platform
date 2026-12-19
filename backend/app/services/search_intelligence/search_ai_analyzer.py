"""GPT-6.2 Astra AI Analysis Engine for Module 2 (Google Search Data Intelligence)."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.search_intelligence import KeywordTrendAnalysis, SearchIntelligenceReport
from app.services.research.openai_client import (
    OpenAIResearchError,
    OpenAIResponsesClient,
)
from app.services.search_intelligence.opportunity_scoring import (
    AggregatedSearchDataset,
    KeywordLocationStats,
    aggregate_search_dataset,
)

logger = logging.getLogger(__name__)

SEARCH_ANALYSIS_DISCLAIMER = (
    "Observed metrics reflect collected Google Ads, Google Trends, or CSV inputs only. "
    "Google Trends values (0-100) are relative interest scores, not absolute search volumes. "
    "Search interest is an exploratory market signal and does not prove property transactions or price appreciation."
)

ASTRA_SEARCH_SYSTEM_INSTRUCTIONS = """
You are a Senior Real-Estate Market & Search Intelligence Analyst advising StepsStone Promoters Pvt. Ltd.
(a plotted and residential real-estate developer in Chennai, Tamil Nadu).

Analyze ONLY the aggregated database metrics JSON supplied in the user prompt.

STRICT FACTUALITY & ANTI-HALLUCINATION RULES:
1. NEVER invent search volumes, percentage growth rates, competition numbers, or location metrics.
2. NEVER equate Google Trends 0-100 relative interest with Google Ads absolute monthly search volume.
3. NEVER claim that search interest proves actual real-estate sales demand or property price increases.
4. Clearly distinguish OBSERVED DATABASE METRICS from AI STRATEGIC INTERPRETATION.
5. For any keyword, category, or monitored location with 0 metrics or < 2 periods, explicitly mark it
   as insufficient data (has_sufficient_data=false) and do NOT extrapolate numbers.
6. Keep outputs concise, evidence-grounded, and actionable for land acquisition and marketing teams.
""".strip()


class SearchAnalysisError(Exception):
    """Raised when GPT-6.2 Astra search analysis fails or returns invalid output."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AstraLocationSummary(BaseModel):
    location_name: str
    observed_summary: str
    ai_interpretation: str
    has_sufficient_data: bool


class AstraKeywordInsight(BaseModel):
    keyword: str
    location_name: str
    demand_summary: str


class AstraSearchIntelligenceOutput(BaseModel):
    """Validated structured response returned by GPT-6.2 Astra."""

    status: Literal["completed", "insufficient_data"]
    executive_summary: str = Field(..., min_length=10)
    high_demand_keywords: list[str] = Field(default_factory=list)
    high_interest_locations: list[str] = Field(default_factory=list)
    growing_search_categories: list[str] = Field(default_factory=list)
    location_comparison: list[AstraLocationSummary] = Field(default_factory=list)
    keyword_interpretations: list[AstraKeywordInsight] = Field(default_factory=list)
    category_findings: list[str] = Field(default_factory=list)
    emerging_opportunities: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    risks_and_limitations: list[str] = Field(default_factory=list)
    data_coverage_note: str
    supporting_data_references: list[str] = Field(default_factory=list)


@dataclass
class TokenUsageLog:
    model: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: Optional[int]


@dataclass
class SearchAnalysisRunResult:
    """Result returned by SearchIntelligenceAIAnalyzer.analyze_and_persist."""

    status: str
    report: SearchIntelligenceReport
    keyword_analyses_saved: int
    keyword_analyses_updated: int
    token_usage: Optional[TokenUsageLog] = None


def _serialize_dataset_for_prompt(dataset: AggregatedSearchDataset) -> str:
    payload = {
        "analysis_period": dataset.analysis_period,
        "total_metrics": dataset.total_metrics,
        "total_keywords_with_data": dataset.total_keywords_with_data,
        "total_locations_with_data": dataset.total_locations_with_data,
        "source_types_present": dataset.source_types_present,
        "categories": [
            {
                "category": c.category,
                "keyword_count": c.keyword_count,
                "metric_record_count": c.metric_record_count,
                "mean_monthly_searches": str(c.mean_monthly_searches)
                if c.mean_monthly_searches is not None
                else None,
                "mean_trend_interest_0_to_100": str(c.mean_trend_interest)
                if c.mean_trend_interest is not None
                else None,
                "has_sufficient_data": c.has_sufficient_data,
            }
            for c in dataset.category_summaries
        ],
        "locations": [
            {
                "location_name": loc.location_name,
                "district": loc.district,
                "corridor": loc.corridor,
                "tracked_keyword_count": loc.tracked_keyword_count,
                "metric_record_count": loc.metric_record_count,
                "distinct_periods": loc.distinct_periods,
                "max_monthly_searches": loc.max_monthly_searches,
                "mean_monthly_searches": str(loc.mean_monthly_searches)
                if loc.mean_monthly_searches is not None
                else None,
                "mean_trend_interest_0_to_100": str(loc.mean_trend_interest)
                if loc.mean_trend_interest is not None
                else None,
                "trend_direction": loc.trend_direction,
                "opportunity_score_0_to_100": str(loc.opportunity_score)
                if loc.opportunity_score is not None
                else None,
                "confidence_score_0_to_1": str(loc.confidence_score),
                "score_explanation": loc.score_explanation,
                "top_keywords": loc.top_keywords,
            }
            for loc in dataset.location_summaries
        ],
        "keyword_location_metrics": [
            {
                "keyword": s.keyword,
                "category": s.category,
                "location_name": s.location_name,
                "source_types": s.source_types,
                "distinct_periods": s.distinct_periods,
                "latest_avg_monthly_searches": s.latest_avg_monthly_searches,
                "mean_avg_monthly_searches": str(s.mean_avg_monthly_searches)
                if s.mean_avg_monthly_searches is not None
                else None,
                "volume_change_pct": str(s.volume_change_pct)
                if s.volume_change_pct is not None
                else None,
                "latest_trend_interest_0_to_100": str(s.latest_trend_interest)
                if s.latest_trend_interest is not None
                else None,
                "trend_point_delta": str(s.trend_point_delta)
                if s.trend_point_delta is not None
                else None,
                "competition_level": s.latest_competition_level,
                "competition_index": str(s.latest_competition_index)
                if s.latest_competition_index is not None
                else None,
                "trend_direction": s.trend_direction,
                "opportunity_score_0_to_100": str(s.score_breakdown.opportunity_score)
                if s.score_breakdown.opportunity_score is not None
                else None,
                "confidence_score": str(s.score_breakdown.confidence_score),
            }
            for s in dataset.keyword_location_stats[:60]
        ],
    }
    return json.dumps(payload, indent=2)


def _overall_dataset_confidence(dataset: AggregatedSearchDataset) -> Decimal:
    if not dataset.location_summaries:
        return Decimal("0.00")
    with_data = [
        loc.confidence_score for loc in dataset.location_summaries if loc.metric_record_count > 0
    ]
    if not with_data:
        return Decimal("0.00")
    return (sum(with_data) / Decimal(len(with_data))).quantize(Decimal("0.01"))


class SearchIntelligenceAIAnalyzer:
    """Reuses OpenAIResponsesClient (GPT-6.2 Astra) to analyze Module 2 metrics."""

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        openai_client: Optional[OpenAIResponsesClient] = None,
    ):
        self.settings = settings or get_settings()
        self._openai_client = openai_client

    def _get_client(self) -> OpenAIResponsesClient:
        if self._openai_client is None:
            self._openai_client = OpenAIResponsesClient(settings=self.settings)
        return self._openai_client

    def analyze_and_persist(
        self,
        db: Session,
        *,
        analysis_period: Optional[str] = None,
        location_names: Optional[list[str]] = None,
        keyword_ids: Optional[list[int]] = None,
        research_run_id: Optional[int] = None,
        report_title: Optional[str] = None,
    ) -> SearchAnalysisRunResult:
        """Aggregate DB metrics, run GPT-6.2 Astra analysis (when data exists), and persist results."""
        dataset = aggregate_search_dataset(
            db,
            analysis_period=analysis_period,
            location_names=location_names,
            keyword_ids=keyword_ids,
        )
        now = datetime.now(timezone.utc)
        period = dataset.analysis_period
        title = report_title or f"Chennai Search Demand Intelligence Report ({period})"

        # Insufficient-data guard: never call LLM or invent insights when zero metrics exist
        if dataset.total_metrics == 0:
            report = self._upsert_report(
                db,
                research_run_id=research_run_id,
                report_title=title,
                report_period=period,
                executive_summary=(
                    "Insufficient data: zero search metrics have been collected or imported yet. "
                    "Configure Google Ads / Trends credentials or upload a CSV file before generating AI insights."
                ),
                key_findings={
                    "status": "insufficient_data",
                    "total_metrics": 0,
                    "source_types_present": [],
                    "locations_analyzed": [loc.location_name for loc in dataset.location_summaries],
                    "disclaimer": SEARCH_ANALYSIS_DISCLAIMER,
                },
                recommendations=[
                    "Collect metrics via Google Ads Keyword Planner or upload a validated CSV dataset."
                ],
                confidence_score=Decimal("0.00"),
                analysis_model="deterministic-insufficient-data",
                generated_at=now,
            )
            db.commit()
            db.refresh(report)
            return SearchAnalysisRunResult(
                status="insufficient_data",
                report=report,
                keyword_analyses_saved=0,
                keyword_analyses_updated=0,
                token_usage=None,
            )

        dataset_json = _serialize_dataset_for_prompt(dataset)
        user_prompt = (
            "Analyze the following collected Google Search Intelligence dataset for Chennai.\n"
            "Distinguish Google Ads absolute monthly searches from Google Trends 0-100 relative "
            "interest, highlight insufficient-data corridors, and produce structured insights.\n\n"
            f"DATASET JSON:\n{dataset_json}"
        )

        client = self._get_client()
        try:
            response = client.run_structured_web_search(
                instructions=ASTRA_SEARCH_SYSTEM_INSTRUCTIONS,
                user_prompt=user_prompt,
                response_schema=AstraSearchIntelligenceOutput,
                enable_web_search=False,
            )
        except OpenAIResearchError as exc:
            logger.error("GPT-6.2 Astra analysis failed (%s): %s", exc.status_code, exc.message)
            raise SearchAnalysisError(exc.message, status_code=exc.status_code) from exc

        parsed = response.parsed
        if not isinstance(parsed, AstraSearchIntelligenceOutput):
            raise SearchAnalysisError(
                "GPT-6.2 Astra returned output that did not match AstraSearchIntelligenceOutput.",
                status_code=502,
            )

        model_used = response.model or self.settings.openai_model
        token_usage = TokenUsageLog(
            model=model_used,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            total_tokens=response.total_tokens,
        )
        logger.info(
            "Module 2 AI analysis completed (model=%s, period=%s, tokens=%s)",
            model_used,
            period,
            response.total_tokens,
        )

        # Map Astra keyword interpretations back onto deterministic keyword-location stats
        interp_map: dict[tuple[str, str], str] = {
            (k.keyword.strip().lower(), k.location_name.strip().lower()): k.demand_summary
            for k in parsed.keyword_interpretations
        }

        saved_kw = 0
        updated_kw = 0
        for stat in dataset.keyword_location_stats:
            summary_text = self._build_keyword_demand_summary(stat, interp_map)
            is_new = self._upsert_keyword_trend_analysis(
                db,
                stat=stat,
                research_run_id=research_run_id,
                analysis_period=period,
                demand_summary=summary_text,
                analysis_model=model_used,
                generated_at=now,
            )
            if is_new:
                saved_kw += 1
            else:
                updated_kw += 1

        overall_conf = _overall_dataset_confidence(dataset)
        has_any_sufficient = any(
            s.score_breakdown.is_sufficient_data for s in dataset.keyword_location_stats
        )
        final_status = (
            parsed.status
            if (has_any_sufficient or parsed.status == "insufficient_data")
            else "insufficient_data"
        )

        key_findings: dict[str, Any] = {
            "status": final_status,
            "total_metrics": dataset.total_metrics,
            "source_types_present": dataset.source_types_present,
            "high_demand_keywords": parsed.high_demand_keywords,
            "high_interest_locations": parsed.high_interest_locations,
            "growing_search_categories": parsed.growing_search_categories,
            "category_findings": parsed.category_findings,
            "location_comparison": [loc.model_dump() for loc in parsed.location_comparison],
            "quantitative_location_scores": [
                {
                    "location_name": loc.location_name,
                    "metric_record_count": loc.metric_record_count,
                    "mean_monthly_searches": str(loc.mean_monthly_searches)
                    if loc.mean_monthly_searches is not None
                    else None,
                    "mean_trend_interest": str(loc.mean_trend_interest)
                    if loc.mean_trend_interest is not None
                    else None,
                    "trend_direction": loc.trend_direction,
                    "opportunity_score": str(loc.opportunity_score)
                    if loc.opportunity_score is not None
                    else None,
                    "confidence_score": str(loc.confidence_score),
                    "score_explanation": loc.score_explanation,
                }
                for loc in dataset.location_summaries
            ],
            "emerging_opportunities": parsed.emerging_opportunities,
            "risks_and_limitations": parsed.risks_and_limitations,
            "data_coverage_note": parsed.data_coverage_note,
            "supporting_data_references": parsed.supporting_data_references,
            "disclaimer": SEARCH_ANALYSIS_DISCLAIMER,
            "token_usage": {
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "total_tokens": response.total_tokens,
            },
        }

        report = self._upsert_report(
            db,
            research_run_id=research_run_id,
            report_title=title,
            report_period=period,
            executive_summary=parsed.executive_summary,
            key_findings=key_findings,
            recommendations=parsed.recommended_next_steps,
            confidence_score=overall_conf,
            analysis_model=model_used,
            generated_at=now,
        )
        db.commit()
        db.refresh(report)

        return SearchAnalysisRunResult(
            status=final_status,
            report=report,
            keyword_analyses_saved=saved_kw,
            keyword_analyses_updated=updated_kw,
            token_usage=token_usage,
        )

    @staticmethod
    def _build_keyword_demand_summary(
        stat: KeywordLocationStats,
        interp_map: dict[tuple[str, str], str],
    ) -> str:
        ai_note = interp_map.get((stat.keyword.lower(), stat.location_name.lower()))
        factual_parts = [f"Observed periods: {len(stat.distinct_periods)} ({', '.join(stat.distinct_periods)})"]
        if stat.mean_avg_monthly_searches is not None:
            factual_parts.append(f"mean monthly searches: {stat.mean_avg_monthly_searches}")
        if stat.mean_trend_interest is not None:
            factual_parts.append(f"mean relative trend interest (0-100): {stat.mean_trend_interest}")
        factual_parts.append(f"sources: {', '.join(stat.source_types)}")
        factual_parts.append(stat.score_breakdown.explanation)

        observed = "Observed data — " + "; ".join(factual_parts)
        if ai_note:
            return f"{observed} | AI interpretation — {ai_note}"
        return observed

    @staticmethod
    def _upsert_keyword_trend_analysis(
        db: Session,
        *,
        stat: KeywordLocationStats,
        research_run_id: Optional[int],
        analysis_period: str,
        demand_summary: str,
        analysis_model: str,
        generated_at: datetime,
    ) -> bool:
        """Insert or update KeywordTrendAnalysis cleanly to prevent duplicate retry rows."""
        existing = db.scalar(
            select(KeywordTrendAnalysis).where(
                KeywordTrendAnalysis.keyword_id == stat.keyword_id,
                KeywordTrendAnalysis.location_id == stat.location_id,
                KeywordTrendAnalysis.analysis_period == analysis_period,
            )
        )
        if existing is not None:
            existing.research_run_id = research_run_id or existing.research_run_id
            existing.demand_summary = demand_summary
            existing.trend_direction = stat.trend_direction
            existing.opportunity_score = stat.score_breakdown.opportunity_score
            existing.confidence_score = stat.score_breakdown.confidence_score
            existing.analysis_model = analysis_model
            existing.generated_at = generated_at
            db.flush()
            return False

        db.add(
            KeywordTrendAnalysis(
                keyword_id=stat.keyword_id,
                location_id=stat.location_id,
                research_run_id=research_run_id,
                analysis_period=analysis_period,
                demand_summary=demand_summary,
                trend_direction=stat.trend_direction,
                opportunity_score=stat.score_breakdown.opportunity_score,
                confidence_score=stat.score_breakdown.confidence_score,
                analysis_model=analysis_model,
                generated_at=generated_at,
            )
        )
        db.flush()
        return True

    @staticmethod
    def _upsert_report(
        db: Session,
        *,
        research_run_id: Optional[int],
        report_title: str,
        report_period: str,
        executive_summary: str,
        key_findings: dict[str, Any],
        recommendations: list[str],
        confidence_score: Decimal,
        analysis_model: str,
        generated_at: datetime,
    ) -> SearchIntelligenceReport:
        stmt = select(SearchIntelligenceReport).where(
            SearchIntelligenceReport.report_period == report_period
        )
        if research_run_id is not None:
            stmt = stmt.where(SearchIntelligenceReport.research_run_id == research_run_id)
        else:
            stmt = stmt.where(SearchIntelligenceReport.report_title == report_title)

        existing = db.scalar(stmt)
        if existing is not None:
            existing.executive_summary = executive_summary
            existing.key_findings = key_findings
            existing.recommendations = recommendations
            existing.confidence_score = confidence_score
            existing.analysis_model = analysis_model
            existing.generated_at = generated_at
            db.flush()
            return existing

        report = SearchIntelligenceReport(
            research_run_id=research_run_id,
            report_title=report_title,
            report_period=report_period,
            executive_summary=executive_summary,
            key_findings=key_findings,
            recommendations=recommendations,
            confidence_score=confidence_score,
            analysis_model=analysis_model,
            generated_at=generated_at,
        )
        db.add(report)
        db.flush()
        return report
