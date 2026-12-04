"""Validated API request contracts."""

from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import AmendmentType

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
JurisdictionText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
]
ListItemText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]


class FeatureAnalysisRequest(BaseModel):
    """Feature context submitted for a cross-jurisdictional analysis."""

    model_config = ConfigDict(extra="forbid")

    feature_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    feature_description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]
    industry: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    jurisdictions: list[JurisdictionText] = Field(min_length=1, max_length=20)
    data_categories: list[ListItemText] = Field(default_factory=list, max_length=50)
    storage_locations: list[ListItemText] = Field(default_factory=list, max_length=50)
    transfer_locations: list[ListItemText] = Field(default_factory=list, max_length=50)


class AmendmentRequest(BaseModel):
    """Input for recording or simulating a change to a regulation."""

    model_config = ConfigDict(extra="forbid")

    regulation_id: UUID
    affected_section: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    old_text: Annotated[str, StringConstraints(max_length=20_000)] = ""
    new_text: Annotated[str, StringConstraints(max_length=20_000)] = ""
    amendment_type: AmendmentType
    effective_date: date | None = None
    is_simulated: bool = True


class RegulationSearchRequest(BaseModel):
    """Semantic evidence query with jurisdiction and regulation filters."""

    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]
    jurisdictions: list[JurisdictionText] = Field(min_length=1, max_length=100)
    regulation_ids: list[UUID] = Field(default_factory=list, max_length=100)
    top_k: int = Field(default=10, ge=1, le=100)
    minimum_relevance: float = Field(default=0.3, ge=0.0, le=1.0)


class LegalAnalysisRequest(BaseModel):
    """Input for evidence-grounded, cross-jurisdictional feature analysis."""

    model_config = ConfigDict(extra="forbid")

    product_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
    ]
    feature_description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)
    ]
    target_jurisdictions: list[JurisdictionText] = Field(min_length=1, max_length=20)
    regulation_ids: list[UUID] = Field(default_factory=list, max_length=100)
