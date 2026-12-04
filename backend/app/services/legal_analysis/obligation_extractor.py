"""Evidence-constrained candidate obligation extraction."""

from uuid import uuid4

from app.prompts.legal_analysis import OBLIGATION_EXTRACTION_PROMPT
from app.schemas.legal_analysis import (
    ExtractedObligation,
    FeatureAnalysisResult,
    ObligationExtractionOutput,
)
from app.schemas.responses import RetrievedLegalEvidence
from app.services.legal_analysis.llm import JsonLLM, parse_model_json


async def extract_obligations(
    feature: FeatureAnalysisResult,
    evidence: list[RetrievedLegalEvidence],
    llm: JsonLLM,
) -> list[ExtractedObligation]:
    """Only create candidates tied to IDs supplied by verified RAG retrieval."""
    raw = await llm.generate_json(
        system_prompt=OBLIGATION_EXTRACTION_PROMPT,
        user_payload={
            "feature_analysis": feature.model_dump(mode="json"),
            "retrieved_evidence": [
                item.model_dump(mode="json") for item in evidence
            ],
        },
    )
    output = parse_model_json(raw, ObligationExtractionOutput)
    return [
        ExtractedObligation(
            id=uuid4(),
            **candidate.model_dump(),
        )
        for candidate in output.obligations
    ]
