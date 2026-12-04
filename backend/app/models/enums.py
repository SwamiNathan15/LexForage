"""Shared enum values for the legal domain models and API schemas."""

from enum import StrEnum


class DocumentType(StrEnum):
    STATUTE = "statute"
    REGULATION = "regulation"
    DIRECTIVE = "directive"
    GUIDANCE = "guidance"
    OTHER = "other"


class IngestionStatus(StrEnum):
    PENDING = "pending"
    INGESTED = "ingested"
    FAILED = "failed"


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class ObligationType(StrEnum):
    PROHIBITION = "prohibition"
    REQUIREMENT = "requirement"
    PERMISSION = "permission"
    REPORTING = "reporting"
    RETENTION = "retention"
    TRANSFER = "transfer"
    OTHER = "other"


class ValidationStatus(StrEnum):
    PENDING = "pending"
    VALIDATED = "validated"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


class ConflictType(StrEnum):
    DIRECT = "direct"
    OPERATIONAL = "operational"
    JURISDICTIONAL = "jurisdictional"
    TEMPORAL = "temporal"
    DATA_TRANSFER = "data_transfer"
    OTHER = "other"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ConflictStatus(StrEnum):
    POTENTIAL = "potential"
    CONFIRMED = "confirmed"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class AmendmentType(StrEnum):
    ADDITION = "addition"
    MODIFICATION = "modification"
    REPEAL = "repeal"
    SIMULATION = "simulation"


class PolicyStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    REVIEW_REQUIRED = "review_required"
    ARCHIVED = "archived"


class UserRole(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"
