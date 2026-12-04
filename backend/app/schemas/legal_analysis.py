"""Typed models for the multi-agent legal analysis workflow."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.enums import ConflictType, ObligationType, Severity, ValidationStatus

ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]
UnknownableText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000),
]
ObligationNature = Literal["mandatory", "conditional", "unclear"]
ConflictClassification = Literal["direct", "conditional", "apparent"]
ConflictAssessmentStatus = Literal[
    "conflicts_detected", "no_conflicts_detected", "insufficient_evidence"
]
CitationStatus = Literal["valid", "invalid", "not_applicable"]
AnalysisResultStatus = Literal["completed", "requires_review", "insufficient_evidence"]


class StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeatureAnalysisResult(StrictSchema):
    product_name: ShortText
    feature_name: UnknownableText = "Unknown"
    product_functionality: UnknownableText = "Unknown"
    data_collected: list[ShortText] = Field(default_factory=lambda: ["Unknown"], max_length=50)
    data_processing_activities: list[ShortText] = Field(
        default_factory=lambda: ["Unknown"], max_length=50
    )
    storage_locations: list[ShortText] = Field(default_factory=lambda: ["Unknown"], max_length=50)
    data_sharing_behavior: list[ShortText] = Field(
        default_factory=lambda: ["Unknown"], max_length=50
    )
    affected_user_types: list[ShortText] = Field(
        default_factory=lambda: ["Unknown"], max_length=50
    )
    relevant_jurisdictions: list[ShortText] = Field(min_length=1, max_length=20)
    potential_regulatory_concerns: list[ShortText] = Field(
        default_factory=lambda: ["Unknown"], max_length=50
    )
    unknown_fields: list[str] = Field(default_factory=list, max_length=20)


class FeatureAnalysisDraft(StrictSchema):
    """Untrusted model output; known input jurisdictions are added by the service."""

    feature_name: UnknownableText = "Unknown"
    product_functionality: UnknownableText = "Unknown"
    data_collected: list[ShortText] = Field(default_factory=list, max_length=50)
    data_processing_activities: list[ShortText] = Field(default_factory=list, max_length=50)
    storage_locations: list[ShortText] = Field(default_factory=list, max_length=50)
    data_sharing_behavior: list[ShortText] = Field(default_factory=list, max_length=50)
    affected_user_types: list[ShortText] = Field(default_factory=list, max_length=50)
    potential_regulatory_concerns: list[ShortText] = Field(default_factory=list, max_length=50)


class ObligationCandidate(StrictSchema):
    """Model-extracted fields before deterministic source validation."""

    source_clause_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    obligation_summary: ShortText
    obligated_entity: ShortText
    action_required: ShortText
    applicability_conditions: list[ShortText] = Field(default_factory=list, max_length=50)
    obligation_type: ObligationType
    obligation_nature: ObligationNature


class ExtractedObligation(ObligationCandidate):
    """An obligation candidate with an application-assigned stable identifier."""

    id: UUID


class ObligationExtractionOutput(StrictSchema):
    obligations: list[ObligationCandidate] = Field(default_factory=list, max_length=100)


class PotentialConflictCandidate(StrictSchema):
    """Untrusted conflict claim. CitationValidator must approve all references."""

    conflict_type: ConflictClassification
    conflict_category: ConflictType
    obligation_a_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    obligation_b_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    explanation: ShortText
    evidence_clause_ids: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    ] = Field(min_length=1, max_length=20)
    severity: Severity
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    conditions: list[ShortText] = Field(default_factory=list, max_length=50)
    technical_implications: ShortText


class ConflictDetectionOutput(StrictSchema):
    assessment: ConflictAssessmentStatus
    findings: list[PotentialConflictCandidate] = Field(default_factory=list, max_length=100)
    insufficient_evidence_reason: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def validate_assessment_consistency(self) -> "ConflictDetectionOutput":
        if self.assessment == "conflicts_detected" and not self.findings:
            raise ValueError("conflicts_detected requires at least one finding.")
        if self.assessment == "no_conflicts_detected" and self.findings:
            raise ValueError("no_conflicts_detected cannot contain findings.")
        return self


class CitationValidationError(StrictSchema):
    code: ShortText
    message: ShortText
    citation_id: str | None = None


class CitationValidationResult(StrictSchema):
    status: CitationStatus
    errors: list[CitationValidationError] = Field(default_factory=list, max_length=100)
    validated_citation_count: int = Field(default=0, ge=0)


class RegulationCitation(StrictSchema):
    regulation_id: UUID
    regulation_name: str
    jurisdiction: str
    section_reference: str


class ObligationReference(StrictSchema):
    id: UUID
    obligation_summary: str
    action_required: str
    source_clause_id: UUID


class ConflictEvidence(StrictSchema):
    clause_id: UUID
    exact_text: str
    page_number: int | None = Field(default=None, ge=1)


class LegalObligationResult(StrictSchema):
    id: UUID
    regulation_id: UUID
    regulation_name: str
    jurisdiction: str
    section_reference: str
    obligation_summary: str
    exact_legal_text: str
    obligated_entity: str
    action_required: str
    applicability_conditions: list[str]
    obligation_type: ObligationType
    obligation_nature: ObligationNature
    source_clause_id: UUID
    validation_status: ValidationStatus


class LegalConflictResult(StrictSchema):
    id: UUID
    conflict_type: ConflictClassification
    conflict_category: ConflictType
    regulation_a: RegulationCitation
    regulation_b: RegulationCitation
    obligation_a: ObligationReference
    obligation_b: ObligationReference
    explanation: str
    evidence: list[ConflictEvidence]
    severity: Severity
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    conditions: list[str]
    technical_implications: str
    conflict_status: Literal["potential"] = "potential"


class Phase4AnalysisResponse(StrictSchema):
    analysis_id: UUID
    feature_analysis: FeatureAnalysisResult
    obligations: list[LegalObligationResult]
    conflicts: list[LegalConflictResult]
    conflict_assessment_status: ConflictAssessmentStatus
    citation_validation: CitationValidationResult
    analysis_status: AnalysisResultStatus
    insufficient_evidence_reason: str | None = None
    disclaimer: str


class AnalysisConflictsResponse(StrictSchema):
    analysis_id: UUID
    conflicts: list[LegalConflictResult]
    conflict_assessment_status: ConflictAssessmentStatus
    analysis_status: AnalysisResultStatus
    disclaimer: str
