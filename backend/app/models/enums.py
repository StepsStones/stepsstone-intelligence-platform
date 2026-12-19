"""Domain enumerations for Module 1 and the Dynamic AI Infrastructure Research Engine."""

from enum import StrEnum


class ProjectStatus(StrEnum):
    """Lifecycle status of an infrastructure project."""

    NEW = "new"
    ONGOING = "ongoing"
    COMPLETED = "completed"
    PROPOSED = "proposed"
    AWAITING_APPROVAL = "awaiting_approval"


class VerificationStatus(StrEnum):
    """Verification state based on source reliability and corroboration."""

    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    UNVERIFIED = "unverified"


class InfrastructureCategory(StrEnum):
    """Standardized infrastructure project categories across all 13 master groups."""

    METRO_RAIL = "Metro Rail"
    HIGHWAY = "National & State Highway"
    ROAD_FLYOVER = "Road Expansion & Flyover"
    AIRPORT = "Airport & Aviation"
    RAILWAY = "Railway & Suburban Rail"
    INDUSTRIAL_IT_PARK = "Industrial & IT Park"
    INDUSTRIAL_PARKS = "Industrial Parks & SIPCOT"
    IT_PARKS = "IT Parks & Technology Hubs"
    PORT_LOGISTICS = "Port & Logistics"
    GOVERNMENT_PROJECT = "Government Development Project"
    WATER_INFRASTRUCTURE = "Water Supply & Infrastructure"
    URBAN_DEVELOPMENT = "Urban Development"
    BRIDGES_CONNECTIVITY = "Bridges & Connectivity"
    TRANSPORT_CONNECTIVITY = "Transport & Connectivity"
    OTHER = "Other Infrastructure"


class ResearchRunStatus(StrEnum):
    """Execution status of an infrastructure research run."""

    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    SKIPPED_DUPLICATE = "skipped_duplicate"


class TriggerType(StrEnum):
    """How a research run was initiated."""

    MANUAL = "manual"
    SCHEDULED = "scheduled"
    N8N_WEBHOOK = "n8n_webhook"


class RelevanceType(StrEnum):
    """Legacy 3-tier mapping retained for Module 1 backward compatibility."""

    DIRECT = "direct"
    NEARBY = "nearby"
    CORRIDOR = "corridor"


class GeographicImpactClassification(StrEnum):
    """Explicit 5-tier StepsStone geographic impact classification."""

    DIRECT_SCOPE = "Direct Scope"
    INDIRECT_CORRIDOR = "Indirect Corridor Association"
    NEARBY_CONFIRMED = "Nearby – Confirmed"
    NEARBY_UNCONFIRMED = "Nearby – Unconfirmed"
    NO_ESTABLISHED_RELATIONSHIP = "No Established Relationship"


class RunScope(StrEnum):
    """Execution scope of an infrastructure research run."""

    CORRIDOR_DISCOVERY = "corridor_discovery"
    PROJECT_DEEP_RESEARCH = "project_deep_research"
    BULK_REFRESH = "bulk_refresh"
    SCHEDULED_CYCLE = "scheduled_cycle"


class BulkFilterMode(StrEnum):
    """Target selection filter for bulk infrastructure research jobs."""

    ALL = "all"
    NEWLY_DISCOVERED = "newly_discovered"
    ONGOING = "ongoing"
    NOT_RESEARCHED_RECENTLY = "not_researched_recently"
    INCOMPLETE_INFO = "incomplete_info"
    STATUS_CHANGED = "status_changed"


class BulkJobStatus(StrEnum):
    """Lifecycle status of a persistent bulk infrastructure research job."""

    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BulkJobItemStatus(StrEnum):
    """Per-project durable state within a bulk research job."""

    PENDING = "pending"
    PROCESSING = "processing"
    RUNNING = "running"
    RETRY_SCHEDULED = "retry_scheduled"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class MediaType(StrEnum):
    """Verified classification for project images, diagrams, and maps."""

    CONSTRUCTION_PHOTO = "construction_photo"
    OFFICIAL_DESIGN = "official_design"
    ROUTE_MAP = "route_map"
    STATION_MAP = "station_map"
    GOVERNMENT_DIAGRAM = "government_diagram"
    GEOGRAPHICAL_MAP = "geographical_map"
    AI_ILLUSTRATION = "ai_illustration"


class ConfidenceLevel(StrEnum):
    """Qualitative confidence indicator for AI intelligence analysis."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SourceTier(StrEnum):
    """Explicit 6-tier source reliability taxonomy for claim and project evidence."""

    OFFICIAL_GOVERNMENT_DOCUMENT = "official_government_document"
    OFFICIAL_IMPLEMENTING_AGENCY = "official_implementing_agency"
    GOVERNMENT_TENDER_PORTAL = "government_tender_portal"
    REPUTABLE_NEWS_PUBLICATION = "reputable_news_publication"
    OTHER_SECONDARY_SOURCE = "other_secondary_source"
    UNVERIFIED_OR_UNAVAILABLE = "unverified_or_unavailable"


class ClaimRelationship(StrEnum):
    """Whether a cited source supports, contradicts, or provides neutral context for a claim."""

    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    NEUTRAL = "neutral"


class ClaimVerificationOutcome(StrEnum):
    """Granular verification outcome per individual project claim."""

    OFFICIALLY_VERIFIED = "officially_verified"
    TENDER_PORTAL_VERIFIED = "tender_portal_verified"
    SECONDARY_CORROBORATED = "secondary_corroborated"
    SINGLE_SECONDARY_REPORT = "single_secondary_report"
    CONFLICTING = "conflicting"
    UNVERIFIED_UNAVAILABLE = "unverified_unavailable"


class TenderLifecycleStatus(StrEnum):
    """Procurement lifecycle states kept strictly independent from infrastructure project status."""

    NOT_PUBLISHED = "Not Published"
    PUBLISHED = "Published"
    CORRIGENDUM_ISSUED = "Corrigendum Issued"
    BID_SUBMISSION_CLOSED = "Bid Submission Closed"
    UNDER_EVALUATION = "Under Evaluation"
    AWARDED = "Awarded"
    CANCELLED = "Cancelled"
    ANNULLED = "Annulled"
    RE_TENDERED = "Re-Tendered"
    UNKNOWN = "Unknown"


class LifecycleEventType(StrEnum):
    """Structured project lifecycle milestone change categories."""

    NEW_ANNOUNCEMENT = "new_announcement"
    ADMINISTRATIVE_APPROVAL = "administrative_approval"
    DPR_APPROVAL = "dpr_approval"
    TENDER_PUBLICATION = "tender_publication"
    TENDER_CANCELLATION = "tender_cancellation"
    CONTRACT_AWARD = "contract_award"
    CONSTRUCTION_COMMENCEMENT = "construction_commencement"
    CONSTRUCTION_PROGRESS = "construction_progress"
    REVISED_PROJECT_COST = "revised_project_cost"
    REVISED_COMPLETION_DATE = "revised_completion_date"
    DELAY = "delay"
    SCOPE_CHANGE = "scope_change"
    ROUTE_OR_ALIGNMENT_CHANGE = "route_or_alignment_change"
    COMPLETION = "completion"
    SUSPENSION_OR_ABANDONMENT = "suspension_or_abandonment"


class ChainageConsistencyStatus(StrEnum):
    """Validation result comparing tender/project chainage bounds against named locations."""

    CONSISTENT = "consistent"
    MISMATCH_FLAGGED = "mismatch_flagged"
    UNVERIFIED = "unverified"


class AutomationExecutionStatus(StrEnum):
    """Lifecycle states for a durable 15-day automation execution."""

    SCHEDULED = "scheduled"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED_OVERLAP = "skipped_overlap"
    SKIPPED_PAUSED = "skipped_paused"
    SKIPPED_DISABLED = "skipped_disabled"


class AutomationStepStatus(StrEnum):
    """Lifecycle status per stage inside an automation execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    BUDGET_BLOCKED = "budget_blocked"
    DEFERRED_NEXT_PHASE = "deferred_next_phase"


class AutomationStage(StrEnum):
    """Ordered pipeline stages for the 15-day infrastructure intelligence cycle."""

    SCHEDULER = "scheduler"
    DISCOVERY = "discovery"
    EVIDENCE_VALIDATION = "evidence_validation"
    DATABASE_UPDATE = "database_update"
    REPORT_GENERATION = "report_generation"
    CONSOLIDATED_REPORT = "consolidated_report"
    EMAIL_DELIVERY = "email_delivery"
    COMPLETED = "completed"


class AutomationTriggerSource(StrEnum):
    """Source that initiated an automation execution."""

    N8N_SCHEDULER = "n8n_scheduler"
    ADMIN_MANUAL = "admin_manual"
    RECOVERY = "recovery"


class BudgetRequestStatus(StrEnum):
    """Outcome classification for recorded paid/tracked API calls."""

    SUCCEEDED = "succeeded"
    INCOMPLETE = "incomplete"
    FAILED = "failed"
    BLOCKED_BUDGET = "blocked_budget"


class EmailDeliveryStatus(StrEnum):
    """Delivery state for automated management briefing emails."""

    NOT_STARTED = "not_started"
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    PARTIAL_FAILURE = "partial_failure"
    CANCELLED = "cancelled"
    SKIPPED_NO_RECIPIENTS = "skipped_no_recipients"
    SKIPPED_DISABLED = "skipped_disabled"
    SKIPPED_DUPLICATE = "skipped_duplicate"
