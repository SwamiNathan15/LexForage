"""Validated API response contracts, including SQLAlchemy serialization."""

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from app.models.enums import (
    AmendmentType,
    AnalysisStatus,
    ConflictStatus,
    ConflictType,
    DocumentType,
    IngestionStatus,
    ObligationType,
    PolicyStatus,
    Severity,
    ValidationStatus,
)


class ORMResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class EvidenceReference(ORMResponse):
    clause_id: UUID
    exact_text: Annotated[str, StringConstraints(min_length=1)]
    page_number: int | None = Field(default=None, ge=1)


class FeatureAnalysisResponse(ORMResponse):
    id: UUID
    feature_name: str
    feature_description: str
    industry: str
    jurisdictions: list[str]
    data_categories: list[str]
    storage_locations: list[str]
    transfer_locations: list[str]
    status: AnalysisStatus
    created_at: datetime
    updated_at: datetime


class RegulationResponse(ORMResponse):
    id: UUID
    title: str
    jurisdiction: str
    document_type: DocumentType
    source_filename: str
    source_path: str
    version: str
    effective_date: date | None
    content_hash: str | None
    ingestion_status: IngestionStatus
    created_at: datetime


class RegulationIngestionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regulation_id: UUID
    id: UUID
    title: str
    jurisdiction: str
    document_version: str
    ingestion_status: IngestionStatus
    total_pages: int
    total_clauses: int
    indexed_clauses: int
    unclassified_chunks: int
    warnings: list[str]
    source_filename: str
    content_type: str
    section_count: int
    filename: str


class LegacyRegulationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    filename: str
    jurisdiction: str
    content_type: str
    section_count: int
    created_at: datetime


class RegulationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regulations: list[RegulationResponse]
    documents: list[LegacyRegulationSummary]
    total: int


class LegalClauseResponse(ORMResponse):
    id: UUID
    regulation_id: UUID
    clause_id: str
    section_number: str | None
    subsection_number: str | None
    exact_text: str
    page_number: int | None
    content_hash: str
    version: int


class RegulationSectionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regulation_id: UUID
    sections: list[LegalClauseResponse]
    total: int
    offset: int
    limit: int


class RetrievedLegalEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: UUID
    regulation_id: UUID
    statute_name: str
    jurisdiction: str
    section_number: str | None
    subsection_number: str | None
    exact_text: Annotated[str, StringConstraints(min_length=1)]
    document_version: str
    content_hash: str
    relevance_score: Annotated[float, Field(ge=0.0, le=1.0)]
    source_page: int | None = Field(default=None, ge=1)


class RegulationSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: list[RetrievedLegalEvidence]
    total_results: int
    insufficient_evidence: bool
    message: str | None = None


class ObligationResponse(ORMResponse):
    id: UUID
    analysis_id: UUID
    clause_id: UUID
    obligation_summary: str
    exact_legal_text: str
    obligated_entity: str
    action_required: str
    applicability_conditions: list[str]
    obligation_type: ObligationType
    validation_status: ValidationStatus
    obligation_nature: str


class ConflictResponse(ORMResponse):
    id: UUID
    analysis_id: UUID
    obligation_a_id: UUID
    obligation_b_id: UUID
    conflict_type: ConflictType
    conflict_classification: str
    explanation: str
    technical_impact: str
    severity: Severity
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    conflict_status: ConflictStatus
    evidence_references: list[EvidenceReference]
    conditions: list[str]


class ArchitectureSpecificationResponse(ORMResponse):
    id: UUID
    analysis_id: UUID
    specification_json: dict[str, JsonValue]
    assumptions: list[str]
    unresolved_questions: list[str]
    validation_status: ValidationStatus
    created_at: datetime


class PolicySpecificationResponse(ORMResponse):
    id: UUID
    analysis_id: UUID
    policy_name: str
    policy_description: str
    applicable_jurisdiction: str
    legal_references: list[str]
    technical_enforcement: str
    policy_status: PolicyStatus


class AmendmentResponse(ORMResponse):
    id: UUID
    regulation_id: UUID
    affected_section: str
    old_text: str
    new_text: str
    amendment_type: AmendmentType
    effective_date: date | None
    is_simulated: bool
    created_at: datetime


class AnalysisVersionResponse(ORMResponse):
    id: UUID
    analysis_id: UUID
    version_number: int
    amendment_id: UUID | None
    change_summary: str
    snapshot_json: dict[str, JsonValue]
    created_at: datetime


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")

    loc: list[str | int]
    msg: str
    type: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: str | list[ErrorDetail]
