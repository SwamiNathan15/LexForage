"""LangGraph orchestration for evidence-grounded feature analysis."""

import logging
from typing import Literal, TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.schemas.legal_analysis import (
    ConflictDetectionOutput,
    ExtractedObligation,
    FeatureAnalysisResult,
    Phase4AnalysisResponse,
)
from app.schemas.requests import LegalAnalysisRequest
from app.schemas.responses import RetrievedLegalEvidence
from app.services.legal_analysis.citation_validator import (
    CitationValidationOutcome,
    DeterministicCitationValidator,
)
from app.services.legal_analysis.conflict_detector import detect_conflicts
from app.services.legal_analysis.feature_analyzer import analyze_feature
from app.services.legal_analysis.llm import JsonLLM
from app.services.legal_analysis.obligation_extractor import extract_obligations
from app.services.legal_analysis.persistence import persist_analysis
from app.services.retrieval_service import (
    InvalidJurisdictionFilterError,
    RetrievalService,
)
from app.services.vector_store import VectorStoreError

logger = logging.getLogger(__name__)


class AnalysisWorkflowState(TypedDict, total=False):
    analysis_id: UUID
    owner_id: UUID
    request: LegalAnalysisRequest
    feature_analysis: FeatureAnalysisResult
    evidence: list[RetrievedLegalEvidence]
    obligations: list[ExtractedObligation]
    conflict_output: ConflictDetectionOutput
    citation_outcome: CitationValidationOutcome
    insufficient_evidence_reason: str | None
    result: Phase4AnalysisResponse


class LegalAnalysisWorkflow:
    """Build and execute the six-node LangGraph analysis pipeline."""

    def __init__(
        self,
        *,
        llm: JsonLLM,
        retrieval_service: RetrievalService,
        session_factory: sessionmaker[Session],
        citation_validator: DeterministicCitationValidator | None = None,
    ) -> None:
        self._llm = llm
        self._retrieval_service = retrieval_service
        self._session_factory = session_factory
        self._citation_validator = citation_validator or DeterministicCitationValidator()
        self._graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(AnalysisWorkflowState)
        graph.add_node("feature_analysis", self._feature_analysis)
        graph.add_node("legal_retrieval", self._legal_retrieval)
        graph.add_node("obligation_extraction", self._obligation_extraction)
        graph.add_node("conflict_detection", self._conflict_detection)
        graph.add_node("citation_validation", self._citation_validation)
        graph.add_node("result_persistence", self._result_persistence)

        graph.add_edge(START, "feature_analysis")
        graph.add_edge("feature_analysis", "legal_retrieval")
        graph.add_conditional_edges(
            "legal_retrieval",
            self._route_after_retrieval,
            {
                "extract": "obligation_extraction",
                "validate": "citation_validation",
            },
        )
        graph.add_edge("obligation_extraction", "conflict_detection")
        graph.add_edge("conflict_detection", "citation_validation")
        graph.add_edge("citation_validation", "result_persistence")
        graph.add_edge("result_persistence", END)
        return graph.compile()

    async def run(
        self,
        request: LegalAnalysisRequest,
        *,
        owner_id: UUID,
    ) -> Phase4AnalysisResponse:
        final_state = await self._graph.ainvoke(
            {
                "analysis_id": uuid4(),
                "owner_id": owner_id,
                "request": request,
                "obligations": [],
                "evidence": [],
            }
        )
        result = final_state.get("result")
        if result is None:
            raise RuntimeError("The legal analysis workflow produced no result.")
        return result

    async def _feature_analysis(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, FeatureAnalysisResult]:
        feature = await analyze_feature(state["request"], self._llm)
        return {"feature_analysis": feature}

    async def _legal_retrieval(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, object]:
        request = state["request"]
        feature = state["feature_analysis"]
        query = f"{request.product_name}\n{request.feature_description}"
        try:
            response = await run_in_threadpool(
                self._retrieval_service.retrieve_relevant_clauses,
                feature_description=query,
                jurisdictions=feature.relevant_jurisdictions,
                regulation_ids=request.regulation_ids or None,
            )
        except InvalidJurisdictionFilterError as error:
            logger.info("No regulatory corpus for requested jurisdiction filter: %s", error)
            return {
                "evidence": [],
                "insufficient_evidence_reason": (
                    "No ingested regulations were found for one or more requested "
                    "jurisdictions."
                ),
            }
        except VectorStoreError:
            raise
        reason = response.message if response.insufficient_evidence else None
        return {
            "evidence": response.results,
            "insufficient_evidence_reason": reason,
        }

    @staticmethod
    def _route_after_retrieval(
        state: AnalysisWorkflowState,
    ) -> Literal["extract", "validate"]:
        return "extract" if state.get("evidence") else "validate"

    async def _obligation_extraction(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, list[ExtractedObligation]]:
        return {
            "obligations": await extract_obligations(
                state["feature_analysis"],
                state.get("evidence", []),
                self._llm,
            )
        }

    async def _conflict_detection(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, ConflictDetectionOutput]:
        output = await detect_conflicts(
            state.get("obligations", []),
            state.get("evidence", []),
            self._llm,
        )
        return {"conflict_output": output}

    async def _citation_validation(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, object]:
        conflicts = state.get("conflict_output")
        if conflicts is None:
            conflicts = ConflictDetectionOutput(
                assessment="insufficient_evidence",
                insufficient_evidence_reason=state.get(
                    "insufficient_evidence_reason",
                    "No source-verified legal clauses were retrieved.",
                ),
            )
        evidence = state.get("evidence", [])
        obligations = state.get("obligations", [])
        outcome = await run_in_threadpool(
            self._validate_citations,
            evidence,
            obligations,
            conflicts,
        )
        return {"citation_outcome": outcome, "conflict_output": conflicts}

    def _validate_citations(
        self,
        evidence: list[RetrievedLegalEvidence],
        obligations: list[ExtractedObligation],
        conflicts: ConflictDetectionOutput,
    ) -> CitationValidationOutcome:
        with self._session_factory() as session:
            return self._citation_validator.validate(
                session,
                evidence,
                obligations,
                conflicts,
            )

    async def _result_persistence(
        self,
        state: AnalysisWorkflowState,
    ) -> dict[str, Phase4AnalysisResponse]:
        result = await run_in_threadpool(
            persist_analysis,
            self._session_factory,
            analysis_id=state["analysis_id"],
            owner_id=state["owner_id"],
            request=state["request"],
            feature=state["feature_analysis"],
            evidence=state.get("evidence", []),
            obligations=state.get("obligations", []),
            conflicts=state["conflict_output"],
            citation_outcome=state["citation_outcome"],
            insufficient_evidence_reason=state.get("insufficient_evidence_reason"),
        )
        return {"result": result}
