"""Cautious comparison of obligations from distinct regulatory sources."""

from itertools import combinations

from app.prompts.legal_analysis import CONFLICT_DETECTION_PROMPT
from app.schemas.legal_analysis import (
    ConflictDetectionOutput,
    ExtractedObligation,
)
from app.schemas.responses import RetrievedLegalEvidence
from app.services.legal_analysis.llm import JsonLLM, parse_model_json

MAX_COMPARISON_PAIRS = 50


async def detect_conflicts(
    obligations: list[ExtractedObligation],
    evidence: list[RetrievedLegalEvidence],
    llm: JsonLLM,
) -> ConflictDetectionOutput:
    """Compare only evidence-backed obligations across different regulations."""
    evidence_by_id = {str(item.clause_id): item for item in evidence}
    pairs = [
        (left, right)
        for left, right in combinations(obligations, 2)
        if _is_comparable(left, right, evidence_by_id)
    ]
    if not pairs:
        return ConflictDetectionOutput(
            assessment="insufficient_evidence",
            insufficient_evidence_reason=(
                "Fewer than two source-backed obligations from distinct regulations "
                "were available for comparison."
            ),
        )

    truncated = len(pairs) > MAX_COMPARISON_PAIRS
    selected_pairs = pairs[:MAX_COMPARISON_PAIRS]
    request_pairs = []
    for left, right in selected_pairs:
        request_pairs.append(
            {
                "obligation_a": _comparison_record(
                    left, evidence_by_id[str(left.source_clause_id)]
                ),
                "obligation_b": _comparison_record(
                    right, evidence_by_id[str(right.source_clause_id)]
                ),
            }
        )

    raw = await llm.generate_json(
        system_prompt=CONFLICT_DETECTION_PROMPT,
        user_payload={"candidate_pairs": request_pairs},
    )
    output = parse_model_json(raw, ConflictDetectionOutput)
    if truncated:
        return output.model_copy(
            update={
                "assessment": "insufficient_evidence",
                "insufficient_evidence_reason": (
                    "Only a subset of candidate obligation pairs could be compared."
                ),
            }
        )
    return output


def _is_comparable(
    left: ExtractedObligation,
    right: ExtractedObligation,
    evidence_by_id: dict[str, RetrievedLegalEvidence],
) -> bool:
    left_evidence = evidence_by_id.get(left.source_clause_id)
    right_evidence = evidence_by_id.get(right.source_clause_id)
    return (
        left.id != right.id
        and left_evidence is not None
        and right_evidence is not None
        and left_evidence.regulation_id != right_evidence.regulation_id
    )


def _comparison_record(
    obligation: ExtractedObligation,
    evidence: RetrievedLegalEvidence,
) -> dict[str, object]:
    return {
        "obligation_id": str(obligation.id),
        "source_clause_id": str(obligation.source_clause_id),
        "regulation_id": str(evidence.regulation_id),
        "regulation_name": evidence.statute_name,
        "jurisdiction": evidence.jurisdiction,
        "section_number": evidence.section_number,
        "subsection_number": evidence.subsection_number,
        "exact_legal_text": evidence.exact_text,
        "obligation_summary": obligation.obligation_summary,
        "obligated_entity": obligation.obligated_entity,
        "action_required": obligation.action_required,
        "applicability_conditions": obligation.applicability_conditions,
        "obligation_type": obligation.obligation_type.value,
        "obligation_nature": obligation.obligation_nature,
    }
