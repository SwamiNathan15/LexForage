"""Persistence and retrieval of normalized Phase 4 analysis results."""

import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.models.entities import (
    Analysis,
    Conflict,
    LegalClause,
    Obligation,
)
from app.models.enums import (
    AnalysisStatus,
    ConflictStatus,
    ValidationStatus,
)
from app.schemas.legal_analysis import (
    AnalysisConflictsResponse,
    AnalysisResultStatus,
    CitationValidationError,
    CitationValidationResult,
    ConflictAssessmentStatus,
    ConflictEvidence,
    ConflictDetectionOutput,
    ExtractedObligation,
    FeatureAnalysisResult,
    LegalConflictResult,
    LegalObligationResult,
    ObligationReference,
    Phase4AnalysisResponse,
    RegulationCitation,
)
from app.schemas.requests import LegalAnalysisRequest
from app.schemas.responses import RetrievedLegalEvidence
from app.services.legal_analysis.citation_validator import (
    CitationValidationOutcome,
    VerifiedCitation,
)

logger = logging.getLogger(__name__)
DISCLAIMER = (
    "LLM-assisted candidate analysis for human review only. Retrieval relevance "
    "does not establish legal applicability. Potential conflicts are not legal "
    "conclusions or legal advice."
)


def persist_analysis(
    session_factory: sessionmaker[Session],
    *,
    analysis_id: UUID,
    owner_id: UUID,
    request: LegalAnalysisRequest,
    feature: FeatureAnalysisResult,
    evidence: list[RetrievedLegalEvidence],
    obligations: list[ExtractedObligation],
    conflicts: ConflictDetectionOutput,
    citation_outcome: CitationValidationOutcome,
    insufficient_evidence_reason: str | None,
) -> Phase4AnalysisResponse:
    citation_result = citation_outcome.result
    valid = citation_result.status != "invalid"
    saved_obligations = obligations if valid else []
    saved_conflicts = conflicts.findings if valid else []
    assessment: ConflictAssessmentStatus = (
        conflicts.assessment if valid else "insufficient_evidence"
    )
    result_status: AnalysisResultStatus
    if not valid:
        result_status = "requires_review"
        insufficient_evidence_reason = (
            "Generated obligation or conflict references failed deterministic "
            "citation validation; those candidates were withheld."
        )
    elif not evidence or assessment == "insufficient_evidence":
        result_status = "insufficient_evidence"
        insufficient_evidence_reason = (
            insufficient_evidence_reason
            or conflicts.insufficient_evidence_reason
            or "There was not enough source-verified evidence to complete the analysis."
        )
    else:
        result_status = "completed"

    analysis = Analysis(
        id=analysis_id,
        owner_id=owner_id,
        feature_name=request.product_name,
        feature_description=request.feature_description,
        industry="Unknown",
        jurisdictions=request.target_jurisdictions,
        data_categories=feature.data_collected,
        storage_locations=feature.storage_locations,
        transfer_locations=["Unknown"],
        status=AnalysisStatus.COMPLETED,
        feature_analysis_json=feature.model_dump(mode="json"),
        citation_validation_status=citation_result.status,
        citation_validation_errors=[
            item.model_dump(mode="json") for item in citation_result.errors
        ],
        citation_validation_count=citation_result.validated_citation_count,
        conflict_assessment_status=assessment,
        result_status=result_status,
        insufficient_evidence_reason=insufficient_evidence_reason,
    )
    obligation_results: list[LegalObligationResult] = []
    obligation_result_by_id: dict[UUID, LegalObligationResult] = {}
    with session_factory() as session:
        try:
            session.add(analysis)
            for candidate in saved_obligations:
                source = citation_outcome.verified_sources[candidate.source_clause_id]
                obligation = Obligation(
                    id=candidate.id,
                    analysis_id=analysis_id,
                    clause_id=source.clause_id,
                    obligation_summary=candidate.obligation_summary,
                    exact_legal_text=source.exact_text,
                    obligated_entity=candidate.obligated_entity,
                    action_required=candidate.action_required,
                    applicability_conditions=candidate.applicability_conditions,
                    obligation_type=candidate.obligation_type,
                    validation_status=ValidationStatus.NEEDS_REVIEW,
                    obligation_nature=candidate.obligation_nature,
                )
                session.add(obligation)
                result = _obligation_result(obligation, source)
                obligation_results.append(result)
                obligation_result_by_id[result.id] = result
            session.flush()

            conflict_results: list[LegalConflictResult] = []
            for candidate in saved_conflicts:
                left_id = UUID(candidate.obligation_a_id)
                right_id = UUID(candidate.obligation_b_id)
                left = obligation_result_by_id[left_id]
                right = obligation_result_by_id[right_id]
                left_source = citation_outcome.verified_sources[
                    str(left.source_clause_id)
                ]
                right_source = citation_outcome.verified_sources[
                    str(right.source_clause_id)
                ]
                evidence_sources = [
                    citation_outcome.verified_sources[source_id]
                    for source_id in dict.fromkeys(candidate.evidence_clause_ids)
                ]
                conflict = Conflict(
                    id=uuid4(),
                    analysis_id=analysis_id,
                    obligation_a_id=left_id,
                    obligation_b_id=right_id,
                    conflict_type=candidate.conflict_category,
                    conflict_classification=candidate.conflict_type,
                    explanation=candidate.explanation,
                    technical_impact=candidate.technical_implications,
                    severity=candidate.severity,
                    confidence=candidate.confidence,
                    conflict_status=ConflictStatus.POTENTIAL,
                    evidence_references=[
                        {
                            "clause_id": str(source.clause_id),
                            "exact_text": source.exact_text,
                            "page_number": source.page_number,
                        }
                        for source in evidence_sources
                    ],
                    conditions=candidate.conditions,
                )
                session.add(conflict)
                conflict_results.append(
                    _conflict_result(
                        conflict,
                        candidate.conflict_type,
                        left,
                        right,
                        left_source,
                        right_source,
                        evidence_sources,
                    )
                )
            session.commit()
        except SQLAlchemyError:
            session.rollback()
            logger.exception("Could not persist analysis %s", analysis_id)
            raise

    return Phase4AnalysisResponse(
        analysis_id=analysis_id,
        feature_analysis=feature,
        obligations=obligation_results,
        conflicts=conflict_results,
        conflict_assessment_status=assessment,
        citation_validation=citation_result,
        analysis_status=result_status,
        insufficient_evidence_reason=insufficient_evidence_reason,
        disclaimer=DISCLAIMER,
    )


def load_phase4_analysis(
    session: Session,
    analysis_id: UUID,
) -> Phase4AnalysisResponse | None:
    """Rebuild a persisted response, hydrating legal text from source tables."""
    try:
        analysis = session.get(Analysis, analysis_id)
        if analysis is None or analysis.feature_analysis_json is None:
            return None
        obligation_rows = session.scalars(
            select(Obligation)
            .options(joinedload(Obligation.legal_clause).joinedload(LegalClause.regulation))
            .where(Obligation.analysis_id == analysis_id)
        ).all()
        conflict_rows = session.scalars(
            select(Conflict).where(Conflict.analysis_id == analysis_id)
        ).all()
        evidence_ids = {
            UUID(str(reference["clause_id"]))
            for conflict in conflict_rows
            for reference in conflict.evidence_references
        }
        source_rows = (
            session.scalars(
                select(LegalClause)
                .options(joinedload(LegalClause.regulation))
                .where(LegalClause.id.in_(evidence_ids))
            ).all()
            if evidence_ids
            else []
        )
    except (SQLAlchemyError, KeyError, ValueError, TypeError) as error:
        logger.exception("Could not load persisted analysis %s", analysis_id)
        raise RuntimeError("Could not load persisted legal analysis.") from error

    sources = {
        row.id: _verified_citation(row)
        for row in [obligation.legal_clause for obligation in obligation_rows]
    }
    sources.update({row.id: _verified_citation(row) for row in source_rows})
    obligation_results = [
        _obligation_result(obligation, sources[obligation.clause_id])
        for obligation in obligation_rows
    ]
    obligations_by_id = {item.id: item for item in obligation_results}
    conflict_results = []
    for row in conflict_rows:
        left = obligations_by_id.get(row.obligation_a_id)
        right = obligations_by_id.get(row.obligation_b_id)
        if left is None or right is None:
            raise RuntimeError("A persisted conflict references a missing obligation.")
        evidence_sources = []
        for reference in row.evidence_references:
            source_id = UUID(str(reference["clause_id"]))
            source = sources.get(source_id)
            if (
                source is None
                or source.exact_text != reference["exact_text"]
                or source.page_number != reference["page_number"]
            ):
                raise RuntimeError("A persisted conflict citation failed source verification.")
            evidence_sources.append(source)
        conflict_results.append(
            _conflict_result(
                row,
                row.conflict_classification,
                left,
                right,
                sources[left.source_clause_id],
                sources[right.source_clause_id],
                evidence_sources,
            )
        )

    citation_status = analysis.citation_validation_status
    assessment = analysis.conflict_assessment_status
    result_status = analysis.result_status
    if citation_status not in {"valid", "invalid", "not_applicable"}:
        raise RuntimeError("Persisted citation validation status is invalid.")
    if assessment not in {
        "conflicts_detected",
        "no_conflicts_detected",
        "insufficient_evidence",
    }:
        raise RuntimeError("Persisted conflict assessment status is invalid.")
    if result_status not in {"completed", "requires_review", "insufficient_evidence"}:
        raise RuntimeError("Persisted analysis result status is invalid.")
    return Phase4AnalysisResponse(
        analysis_id=analysis.id,
        feature_analysis=FeatureAnalysisResult.model_validate(
            analysis.feature_analysis_json
        ),
        obligations=obligation_results,
        conflicts=conflict_results,
        conflict_assessment_status=assessment,
        citation_validation=CitationValidationResult(
            status=citation_status,
            errors=[
                CitationValidationError.model_validate(item)
                for item in analysis.citation_validation_errors
            ],
            validated_citation_count=analysis.citation_validation_count,
        ),
        analysis_status=result_status,
        insufficient_evidence_reason=analysis.insufficient_evidence_reason,
        disclaimer=DISCLAIMER,
    )


def conflicts_response(
    analysis: Phase4AnalysisResponse,
) -> AnalysisConflictsResponse:
    return AnalysisConflictsResponse(
        analysis_id=analysis.analysis_id,
        conflicts=analysis.conflicts,
        conflict_assessment_status=analysis.conflict_assessment_status,
        analysis_status=analysis.analysis_status,
        disclaimer=analysis.disclaimer,
    )


def _obligation_result(
    obligation: Obligation,
    source: VerifiedCitation,
) -> LegalObligationResult:
    return LegalObligationResult(
        id=obligation.id,
        regulation_id=source.regulation_id,
        regulation_name=source.regulation_name,
        jurisdiction=source.jurisdiction,
        section_reference=source.section_reference,
        obligation_summary=obligation.obligation_summary,
        exact_legal_text=source.exact_text,
        obligated_entity=obligation.obligated_entity,
        action_required=obligation.action_required,
        applicability_conditions=obligation.applicability_conditions,
        obligation_type=obligation.obligation_type,
        obligation_nature=obligation.obligation_nature,
        source_clause_id=source.clause_id,
        validation_status=obligation.validation_status,
    )


def _conflict_result(
    conflict: Conflict,
    classification: str,
    left: LegalObligationResult,
    right: LegalObligationResult,
    left_source: VerifiedCitation,
    right_source: VerifiedCitation,
    evidence_sources: list[VerifiedCitation],
) -> LegalConflictResult:
    return LegalConflictResult(
        id=conflict.id,
        conflict_type=classification,
        conflict_category=conflict.conflict_type,
        regulation_a=_regulation_citation(left_source),
        regulation_b=_regulation_citation(right_source),
        obligation_a=_obligation_reference(left),
        obligation_b=_obligation_reference(right),
        explanation=conflict.explanation,
        evidence=[
            ConflictEvidence(
                clause_id=source.clause_id,
                exact_text=source.exact_text,
                page_number=source.page_number,
            )
            for source in evidence_sources
        ],
        severity=conflict.severity,
        confidence=conflict.confidence,
        conditions=conflict.conditions,
        technical_implications=conflict.technical_impact,
        conflict_status="potential",
    )


def _regulation_citation(source: VerifiedCitation) -> RegulationCitation:
    return RegulationCitation(
        regulation_id=source.regulation_id,
        regulation_name=source.regulation_name,
        jurisdiction=source.jurisdiction,
        section_reference=source.section_reference,
    )


def _obligation_reference(
    obligation: LegalObligationResult,
) -> ObligationReference:
    return ObligationReference(
        id=obligation.id,
        obligation_summary=obligation.obligation_summary,
        action_required=obligation.action_required,
        source_clause_id=obligation.source_clause_id,
    )


def _verified_citation(clause: LegalClause) -> VerifiedCitation:
    if clause.regulation is None:
        raise RuntimeError("A persisted legal clause has no regulation.")
    return VerifiedCitation(
        clause_id=clause.id,
        regulation_id=clause.regulation.id,
        regulation_name=clause.regulation.title,
        jurisdiction=clause.regulation.jurisdiction,
        section_number=clause.section_number,
        subsection_number=clause.subsection_number,
        exact_text=clause.exact_text,
        page_number=clause.page_number,
        content_hash=clause.content_hash,
        document_version=clause.regulation.version,
    )


