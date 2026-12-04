"""Feature fact extraction with explicit unknown handling."""

from app.prompts.legal_analysis import FEATURE_ANALYSIS_PROMPT
from app.schemas.legal_analysis import FeatureAnalysisDraft, FeatureAnalysisResult
from app.schemas.requests import LegalAnalysisRequest
from app.services.legal_analysis.llm import JsonLLM, parse_model_json


_LIST_FIELDS = (
    "data_collected",
    "data_processing_activities",
    "storage_locations",
    "data_sharing_behavior",
    "affected_user_types",
    "potential_regulatory_concerns",
)


async def analyze_feature(
    request: LegalAnalysisRequest,
    llm: JsonLLM,
) -> FeatureAnalysisResult:
    """Extract facts without filling gaps with assumptions."""
    raw = await llm.generate_json(
        system_prompt=FEATURE_ANALYSIS_PROMPT,
        user_payload={
            "product_name": request.product_name,
            "feature_description": request.feature_description,
            "target_jurisdictions": request.target_jurisdictions,
        },
    )
    draft = parse_model_json(raw, FeatureAnalysisDraft)
    normalized_lists = {
        field: _unknown_if_empty(getattr(draft, field))
        for field in _LIST_FIELDS
    }
    unknown_fields = [
        "feature_name"
        for value in (draft.feature_name,)
        if value.casefold() == "unknown"
    ]
    unknown_fields.extend(
        field
        for field, values in normalized_lists.items()
        if values == ["Unknown"]
    )
    if draft.product_functionality.casefold() == "unknown":
        unknown_fields.append("product_functionality")

    return FeatureAnalysisResult(
        product_name=request.product_name,
        feature_name=draft.feature_name,
        product_functionality=draft.product_functionality,
        data_collected=normalized_lists["data_collected"],
        data_processing_activities=normalized_lists["data_processing_activities"],
        storage_locations=normalized_lists["storage_locations"],
        data_sharing_behavior=normalized_lists["data_sharing_behavior"],
        affected_user_types=normalized_lists["affected_user_types"],
        relevant_jurisdictions=request.target_jurisdictions,
        potential_regulatory_concerns=normalized_lists[
            "potential_regulatory_concerns"
        ],
        unknown_fields=unknown_fields,
    )


def _unknown_if_empty(values: list[str]) -> list[str]:
    return values or ["Unknown"]
