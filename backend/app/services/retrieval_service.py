"""Citation-grounded semantic retrieval; this service returns evidence only."""

import logging
import re
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.models.entities import LegalClause, Regulation
from app.schemas.responses import RegulationSearchResponse, RetrievedLegalEvidence
from app.services.vector_store import VectorMatch, VectorStore, VectorStoreError

logger = logging.getLogger(__name__)
_TOKEN = re.compile(r"[^\W_]{3,}", re.UNICODE)
_STOP_WORDS = {
    "and",
    "are",
    "for",
    "from",
    "into",
    "that",
    "the",
    "this",
    "with",
}


class RetrievalError(RuntimeError):
    """Base error for a retrieval request that could not be completed."""


class InvalidJurisdictionFilterError(RetrievalError):
    """A requested jurisdiction is not present in the legal corpus."""


class RegulationFilterNotFoundError(RetrievalError):
    """One or more requested regulation IDs do not exist."""


class RetrievalDatabaseError(RetrievalError):
    """SQLite could not verify or load citation sources."""


def extract_search_concepts(query: str) -> set[str]:
    """Extract useful lexical concepts for deterministic tie-breaking."""
    return {
        token.casefold()
        for token in _TOKEN.findall(query)
        if token.casefold() not in _STOP_WORDS
    }


class RetrievalService:
    """Reusable service for API handlers and later graph-based agents."""

    def __init__(
        self,
        vector_store: VectorStore,
        session_factory: sessionmaker[Session],
        default_top_k: int = 10,
        default_minimum_relevance: float = 0.3,
    ) -> None:
        self._vector_store = vector_store
        self._session_factory = session_factory
        self._default_top_k = default_top_k
        self._default_minimum_relevance = default_minimum_relevance

    def retrieve_relevant_clauses(
        self,
        feature_description: str,
        jurisdictions: Sequence[str],
        regulation_ids: Sequence[UUID] | None = None,
        top_k: int | None = None,
        minimum_relevance: float | None = None,
    ) -> RegulationSearchResponse:
        """Return verified source clauses, never legal conclusions."""
        query = feature_description.strip()
        if not query:
            raise ValueError("A non-empty feature description is required.")
        if not jurisdictions:
            raise ValueError("At least one jurisdiction is required.")
        resolved_top_k = top_k if top_k is not None else self._default_top_k
        threshold = (
            minimum_relevance
            if minimum_relevance is not None
            else self._default_minimum_relevance
        )
        if not 1 <= resolved_top_k <= 100:
            raise ValueError("top_k must be between 1 and 100.")
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("minimum_relevance must be between 0 and 1.")

        with self._session_factory() as session:
            canonical_jurisdictions, normalized_regulation_ids = self._validate_filters(
                session,
                jurisdictions,
                regulation_ids,
            )
            try:
                matches = self._vector_store.query(
                    query_text=query,
                    jurisdictions=canonical_jurisdictions,
                    regulation_ids=[
                        str(regulation_id) for regulation_id in normalized_regulation_ids
                    ]
                    if normalized_regulation_ids
                    else None,
                    top_k=resolved_top_k,
                )
            except VectorStoreError:
                raise

            evidence = self._verify_and_rank(
                session,
                matches,
                canonical_jurisdictions,
                normalized_regulation_ids,
                extract_search_concepts(query),
                threshold,
            )
            evidence = evidence[:resolved_top_k]

        insufficient = not evidence
        return RegulationSearchResponse(
            query=query,
            results=evidence,
            total_results=len(evidence),
            insufficient_evidence=insufficient,
            message=(
                "Insufficient source-verified evidence met the relevance threshold. "
                "This does not establish that no legal requirements apply."
                if insufficient
                else None
            ),
        )

    @staticmethod
    def _validate_filters(
        session: Session,
        jurisdictions: Sequence[str],
        regulation_ids: Sequence[UUID] | None,
    ) -> tuple[list[str], list[UUID]]:
        requested = list(dict.fromkeys(value.strip() for value in jurisdictions))
        if any(not value for value in requested):
            raise ValueError("Jurisdiction filters must not be blank.")
        try:
            available_jurisdictions = session.scalars(
                select(Regulation.jurisdiction).distinct()
            ).all()
            jurisdiction_names = {
                jurisdiction.casefold(): jurisdiction
                for jurisdiction in available_jurisdictions
            }
            unknown_jurisdictions = [
                value for value in requested if value.casefold() not in jurisdiction_names
            ]
            if unknown_jurisdictions:
                raise InvalidJurisdictionFilterError(
                    "Unknown jurisdiction filter(s): "
                    + ", ".join(unknown_jurisdictions)
                )
            canonical = [jurisdiction_names[value.casefold()] for value in requested]
            normalized_ids = list(dict.fromkeys(regulation_ids or []))
            if normalized_ids:
                existing_ids = set(
                    session.scalars(
                        select(Regulation.id).where(Regulation.id.in_(normalized_ids))
                    ).all()
                )
                missing = [value for value in normalized_ids if value not in existing_ids]
                if missing:
                    raise RegulationFilterNotFoundError(
                        "Unknown regulation ID filter(s): "
                        + ", ".join(str(value) for value in missing)
                    )
        except (InvalidJurisdictionFilterError, RegulationFilterNotFoundError):
            raise
        except SQLAlchemyError as error:
            logger.exception("Could not validate legal retrieval filters")
            raise RetrievalDatabaseError("Could not validate retrieval filters.") from error
        return canonical, normalized_ids

    @staticmethod
    def _verify_and_rank(
        session: Session,
        matches: Sequence[VectorMatch],
        jurisdictions: Sequence[str],
        regulation_ids: Sequence[UUID],
        concepts: set[str],
        minimum_relevance: float,
    ) -> list[RetrievedLegalEvidence]:
        verified_ids: list[UUID] = []
        match_by_id: dict[UUID, VectorMatch] = {}
        for match in matches:
            try:
                clause_uuid = UUID(match.clause_id)
            except ValueError:
                logger.warning("Rejected vector result with invalid clause ID %s", match.clause_id)
                continue
            if clause_uuid not in match_by_id:
                verified_ids.append(clause_uuid)
                match_by_id[clause_uuid] = match
        if not verified_ids:
            return []

        try:
            clauses = session.scalars(
                select(LegalClause)
                .options(joinedload(LegalClause.regulation))
                .where(LegalClause.id.in_(verified_ids))
            ).all()
        except SQLAlchemyError as error:
            logger.exception("Could not verify vector results against SQLite")
            raise RetrievalDatabaseError("Could not verify legal source records.") from error

        jurisdiction_set = {value.casefold() for value in jurisdictions}
        regulation_set = set(regulation_ids)
        evidence_with_tiebreak: list[tuple[float, int, RetrievedLegalEvidence]] = []
        for clause in clauses:
            match = match_by_id[clause.id]
            regulation = clause.regulation
            if regulation is None:
                logger.warning("Rejected orphan legal clause %s", clause.id)
                continue
            if regulation.jurisdiction.casefold() not in jurisdiction_set:
                continue
            if regulation_set and regulation.id not in regulation_set:
                continue
            if not RetrievalService._metadata_matches(match, clause, regulation):
                logger.warning("Rejected stale or inconsistent vector metadata for %s", clause.id)
                continue

            relevance = max(0.0, min(1.0, 1.0 - match.distance))
            if relevance < minimum_relevance:
                continue
            lexical_overlap = sum(
                concept in clause.exact_text.casefold() for concept in concepts
            )
            evidence_with_tiebreak.append(
                (
                    relevance,
                    lexical_overlap,
                    RetrievedLegalEvidence(
                        clause_id=clause.id,
                        regulation_id=regulation.id,
                        statute_name=regulation.title,
                        jurisdiction=regulation.jurisdiction,
                        section_number=clause.section_number,
                        subsection_number=clause.subsection_number,
                        exact_text=clause.exact_text,
                        document_version=regulation.version,
                        content_hash=clause.content_hash,
                        relevance_score=relevance,
                        source_page=clause.page_number,
                    ),
                )
            )
        evidence_with_tiebreak.sort(key=lambda item: (-item[0], -item[1]))
        return [item[2] for item in evidence_with_tiebreak]

    @staticmethod
    def _metadata_matches(
        match: VectorMatch,
        clause: LegalClause,
        regulation: Regulation,
    ) -> bool:
        metadata = match.metadata
        return (
            metadata["clause_id"] == str(clause.id)
            and metadata["regulation_id"] == str(regulation.id)
            and metadata["statute_name"] == regulation.title
            and metadata["jurisdiction"] == regulation.jurisdiction
            and metadata["section_number"] == (clause.section_number or "")
            and metadata["subsection_number"] == (clause.subsection_number or "")
            and metadata["document_version"] == regulation.version
            and metadata["content_hash"] == clause.content_hash
        )
