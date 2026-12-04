"""Conservative, explainable analysis helpers for the MVP."""

import re
from collections.abc import Iterable
from uuid import uuid4

from app.models.workflows import RegulationSection

DIMENSIONS = ("code_quality", "security", "efficiency", "accessibility")
DISCLAIMER = (
    "This MVP uses keyword overlap to surface clauses for review. It does not "
    "determine legal conflicts and is not legal advice."
)
_STOP_WORDS = {
    "about", "after", "against", "also", "and", "are", "because", "been",
    "being", "between", "both", "could", "does", "during", "each", "from",
    "data", "have", "into", "must", "only", "other", "shall", "should", "such",
    "than", "that", "their", "there", "these", "they", "this", "those",
    "through", "under", "upon", "very", "which", "while", "with", "within",
    "would",
}


def terms(text: str) -> set[str]:
    return {
        word.casefold()
        for word in re.findall(r"[^\W_]{4,}", text, flags=re.UNICODE)
        if word.casefold() not in _STOP_WORDS
    }


def find_clause_matches(
    requirements: dict[str, str],
    sections: Iterable[RegulationSection],
    jurisdiction_by_document: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    """Return possible term-overlap candidates, never asserted legal conflicts."""
    section_list = list(sections)
    matches: list[dict[str, object]] = []
    for dimension in DIMENSIONS:
        requirement_terms = terms(requirements[dimension])
        for section in section_list:
            shared_terms = sorted(requirement_terms & terms(section.text))
            if shared_terms:
                matches.append(
                    {
                        "id": str(uuid4()),
                        "dimension": dimension,
                        "document_id": section.document_id,
                        "jurisdiction": (
                            jurisdiction_by_document.get(section.document_id)
                            if jurisdiction_by_document is not None
                            else None
                        ),
                        "section_id": section.id,
                        "section_title": section.title,
                        "matched_terms": shared_terms,
                        "status": "review_required",
                        "explanation": (
                            "Term overlap found. This is a retrieval signal only; "
                            "it does not establish legal incompatibility."
                        ),
                    }
                )
    return matches


def build_analysis_result(
    analysis_id: str,
    feature: str,
    jurisdictions: list[str],
    requirements: dict[str, str],
    sections: Iterable[RegulationSection],
    jurisdiction_by_document: dict[str, str],
) -> dict[str, object]:
    conflicts = find_clause_matches(requirements, sections, jurisdiction_by_document)
    conflicts_by_dimension: dict[str, list[dict[str, object]]] = {
        dimension: [
            conflict for conflict in conflicts if conflict["dimension"] == dimension
        ]
        for dimension in DIMENSIONS
    }
    matrix = [
        {
            "dimension": dimension,
            "jurisdiction": jurisdiction,
            "status": (
                "review_required"
                if any(
                    conflict["dimension"] == dimension
                    and conflict["jurisdiction"] == jurisdiction
                    for conflict in conflicts
                )
                else "no_keyword_overlap_found"
            ),
            "matches": [
                conflict
                for conflict in conflicts
                if conflict["dimension"] == dimension
                and conflict["jurisdiction"] == jurisdiction
            ],
        }
        for dimension in DIMENSIONS
        for jurisdiction in jurisdictions
    ]
    policies = [
        {
            "dimension": dimension,
            "requirement": requirements[dimension],
            "source_clause_ids": [
                conflict["section_id"]
                for conflict in conflicts_by_dimension[dimension]
            ],
            "status": "needs_legal_review",
        }
        for dimension in DIMENSIONS
    ]
    return {
        "id": analysis_id,
        "feature": feature,
        "jurisdictions": jurisdictions,
        "requirements": requirements,
        "status": "completed",
        "conflicts": conflicts,
        "matrix": matrix,
        "architecture": {
            "feature": feature,
            "jurisdictions": jurisdictions,
            "quality_requirements": requirements,
            "source": "User-provided feature requirements; no architecture was inferred.",
        },
        "policies": policies,
        "disclaimer": DISCLAIMER,
    }
