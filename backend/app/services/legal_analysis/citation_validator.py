"""Deterministic citation checks against authoritative SQLite records."""

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.models.entities import LegalClause
from app.schemas.legal_analysis import (
    CitationValidationError,
    CitationValidationResult,
    ConflictDetectionOutput,
    ExtractedObligation,
)
from app.schemas.responses import RetrievedLegalEvidence

logger = logging.getLogger(__name__)


class CitationValidationDatabaseError(RuntimeError):
    """SQLite could not verify one or more citation records."""


@dataclass(frozen=True)
class VerifiedCitation:
    clause_id: UUID
    regulation_id: UUID
    regulation_name: str
    jurisdiction: str
    section_number: str | None
    subsection_number: str | None
    exact_text: str
    page_number: int | None
    content_hash: str
    document_version: str

    @property
    def section_reference(self) -> str:
        if self.section_number is None:
            return "Unknown"
        if self.subsection_number is None:
            return self.section_number
        return f"{self.section_number}({self.subsection_number})"


@dataclass(frozen=True)
class CitationValidationOutcome:
    result: CitationValidationResult
    verified_sources: dict[str, VerifiedCitation]


class DeterministicCitationValidator:
    """Reject model claims that do not exactly resolve to retrieved SQLite sources."""

    def validate(
        self,
        session: Session,
        evidence: list[RetrievedLegalEvidence],
        obligations: list[ExtractedObligation],
        conflicts: ConflictDetectionOutput,
    ) -> CitationValidationOutcome:
        evidence_ids = {str(item.clause_id) for item in evidence}
        requested_ids = set(evidence_ids)
        requested_ids.update(item.source_clause_id for item in obligations)
        for conflict in conflicts.findings:
            requested_ids.update(conflict.evidence_clause_ids)

        parsed_ids: set[UUID] = set()
        errors: list[CitationValidationError] = []
        for source_id in requested_ids:
            try:
                parsed_ids.add(UUID(source_id))
            except ValueError:
                errors.append(
                    CitationValidationError(
                        code="malformed_clause_id",
                        message="A cited clause ID is not a valid UUID.",
                        citation_id=source_id,
                    )
                )

        sources = self._load_sources(session, parsed_ids)
        verified_sources = {
            str(citation.clause_id): citation for citation in sources.values()
        }

        for item in evidence:
            source_id = str(item.clause_id)
            source = verified_sources.get(source_id)
            if source is None:
                errors.append(
                    CitationValidationError(
                        code="missing_source_clause",
                        message="The retrieved clause does not exist in SQLite.",
                        citation_id=source_id,
                    )
                )
            elif not self._matches_evidence(item, source):
                errors.append(
                    CitationValidationError(
                        code="source_mismatch",
                        message=(
                            "Retrieved citation metadata or quoted text does not match "
                            "the SQLite source."
                        ),
                        citation_id=source_id,
                    )
                )

        for obligation in obligations:
            source_id = obligation.source_clause_id
            source = verified_sources.get(source_id)
            if source is None or source_id not in evidence_ids:
                errors.append(
                    CitationValidationError(
                        code="invalid_obligation_source",
                        message=(
                            "An obligation must reference a clause included in verified "
                            "retrieval evidence."
                        ),
                        citation_id=source_id,
                    )
                )

        obligations_by_id = {str(item.id): item for item in obligations}
        for conflict in conflicts.findings:
            left = obligations_by_id.get(conflict.obligation_a_id)
            right = obligations_by_id.get(conflict.obligation_b_id)
            if left is None or right is None or left.id == right.id:
                errors.append(
                    CitationValidationError(
                        code="invalid_conflict_obligations",
                        message=(
                            "A conflict must reference two distinct obligations in "
                            "this analysis."
                        ),
                    )
                )
                continue
            left_source = verified_sources.get(left.source_clause_id)
            right_source = verified_sources.get(right.source_clause_id)
            if (
                left_source is None
                or right_source is None
                or left_source.regulation_id == right_source.regulation_id
            ):
                errors.append(
                    CitationValidationError(
                        code="conflict_sources_not_distinct",
                        message=(
                            "A potential conflict must compare obligations from "
                            "different verified regulations."
                        ),
                    )
                )
            conflict_sources = set(conflict.evidence_clause_ids)
            expected_sources = {left.source_clause_id, right.source_clause_id}
            if not expected_sources.issubset(conflict_sources):
                errors.append(
                    CitationValidationError(
                        code="incomplete_conflict_evidence",
                        message=(
                            "Conflict evidence must cite the source clause for both "
                            "obligations."
                        ),
                    )
                )
            for source_id in conflict_sources:
                if source_id not in verified_sources or source_id not in evidence_ids:
                    errors.append(
                        CitationValidationError(
                            code="invalid_conflict_evidence",
                            message=(
                                "A conflict evidence item does not resolve to retrieved "
                                "SQLite source text."
                            ),
                            citation_id=source_id,
                        )
                    )

        if errors:
            status = "invalid"
        elif evidence or obligations or conflicts.findings:
            status = "valid"
        else:
            status = "not_applicable"
        return CitationValidationOutcome(
            result=CitationValidationResult(
                status=status,
                errors=errors,
                validated_citation_count=len(
                    evidence_ids.intersection(verified_sources)
                ),
            ),
            verified_sources=verified_sources,
        )

    @staticmethod
    def _load_sources(
        session: Session,
        clause_ids: set[UUID],
    ) -> dict[UUID, VerifiedCitation]:
        if not clause_ids:
            return {}
        try:
            clauses = session.scalars(
                select(LegalClause)
                .options(joinedload(LegalClause.regulation))
                .where(LegalClause.id.in_(clause_ids))
            ).all()
        except SQLAlchemyError as error:
            logger.exception("Could not verify legal citation records")
            raise CitationValidationDatabaseError(
                "Could not verify citations against SQLite."
            ) from error
        verified: dict[UUID, VerifiedCitation] = {}
        for clause in clauses:
            regulation = clause.regulation
            if regulation is None:
                continue
            verified[clause.id] = VerifiedCitation(
                clause_id=clause.id,
                regulation_id=regulation.id,
                regulation_name=regulation.title,
                jurisdiction=regulation.jurisdiction,
                section_number=clause.section_number,
                subsection_number=clause.subsection_number,
                exact_text=clause.exact_text,
                page_number=clause.page_number,
                content_hash=clause.content_hash,
                document_version=regulation.version,
            )
        return verified

    @staticmethod
    def _matches_evidence(
        evidence: RetrievedLegalEvidence,
        source: VerifiedCitation,
    ) -> bool:
        return (
            evidence.clause_id == source.clause_id
            and evidence.regulation_id == source.regulation_id
            and evidence.statute_name == source.regulation_name
            and evidence.jurisdiction == source.jurisdiction
            and evidence.section_number == source.section_number
            and evidence.subsection_number == source.subsection_number
            and evidence.exact_text == source.exact_text
            and evidence.source_page == source.page_number
            and evidence.content_hash == source.content_hash
            and evidence.document_version == source.document_version
        )
