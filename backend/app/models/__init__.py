"""Export all ORM models so Alembic and SQLAlchemy metadata discover them."""

from app.models.automation import (
    ApiBudgetUsageLog,
    AutomationConsolidatedReport,
    AutomationEmailDelivery,
    AutomationExecution,
    AutomationExecutionStep,
    AutomationProjectReportLink,
    AutomationSchedule,
)
from app.models.infrastructure import (
    AIAnalysis,
    InfrastructureProject,
    InfrastructureSource,
    MonitoredLocation,
    ProjectLocationMapping,
    ProjectStatusHistory,
    ResearchRun,
)
from app.models.research_engine import (
    BulkResearchJob,
    BulkResearchJobItem,
    ProjectEvidenceClaim,
    ProjectLifecycleEvent,
    ProjectMedia,
    ProjectTender,
    TenderStatusHistory,
)
from app.models.search_intelligence import (
    CompetitorBrand,
    CompetitorProject,
    KeywordMaster,
    KeywordMetric,
    KeywordResearchRun,
    KeywordTrendAnalysis,
    SearchIntelligenceReport,
)

__all__ = [
    "AIAnalysis",
    "ApiBudgetUsageLog",
    "AutomationConsolidatedReport",
    "AutomationEmailDelivery",
    "AutomationExecution",
    "AutomationExecutionStep",
    "AutomationProjectReportLink",
    "AutomationSchedule",
    "BulkResearchJob",
    "BulkResearchJobItem",
    "CompetitorBrand",
    "CompetitorProject",
    "InfrastructureProject",
    "InfrastructureSource",
    "KeywordMaster",
    "KeywordMetric",
    "KeywordResearchRun",
    "KeywordTrendAnalysis",
    "MonitoredLocation",
    "ProjectEvidenceClaim",
    "ProjectLifecycleEvent",
    "ProjectLocationMapping",
    "ProjectMedia",
    "ProjectStatusHistory",
    "ProjectTender",
    "ResearchRun",
    "SearchIntelligenceReport",
    "TenderStatusHistory",
]
