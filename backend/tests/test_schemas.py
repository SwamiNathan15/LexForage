from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from tests.auth_helpers import configure_test_admin
from app.models.enums import AmendmentType
from app.schemas import (
    AmendmentRequest,
    AmendmentResponse,
    AnalysisVersionResponse,
    ArchitectureSpecificationResponse,
    ConflictResponse,
    ErrorResponse,
    FeatureAnalysisRequest,
    FeatureAnalysisResponse,
    LegalClauseResponse,
    ObligationResponse,
    PolicySpecificationResponse,
    RegulationResponse,
)
from app.models.database import Database
from tests.test_domain_models import _legal_graph


def test_feature_analysis_request_validates_fields_and_rejects_invalid_input() -> None:
    payload = {
        "feature_name": "Customer profiles",
        "feature_description": "Manage account data.",
        "industry": "Technology",
        "jurisdictions": ["Exampleland"],
        "data_categories": ["personal data"],
        "storage_locations": ["Exampleland"],
        "transfer_locations": [],
    }
    request = FeatureAnalysisRequest.model_validate(payload)
    assert request.jurisdictions == ["Exampleland"]

    with pytest.raises(ValidationError):
        FeatureAnalysisRequest.model_validate({**payload, "jurisdictions": []})
    with pytest.raises(ValidationError):
        FeatureAnalysisRequest.model_validate({**payload, "industry": "  "})
    with pytest.raises(ValidationError):
        FeatureAnalysisRequest.model_validate({**payload, "unexpected": "field"})


def test_amendment_request_parses_uuid_enum_and_date() -> None:
    regulation_id = uuid4()
    request = AmendmentRequest.model_validate(
        {
            "regulation_id": str(regulation_id),
            "affected_section": "12.4",
            "old_text": "Existing legal text.",
            "new_text": "Updated legal text.",
            "amendment_type": "modification",
            "effective_date": "2026-01-01",
        }
    )
    assert request.regulation_id == regulation_id
    assert request.amendment_type is AmendmentType.MODIFICATION
    assert request.effective_date == date(2026, 1, 1)

    with pytest.raises(ValidationError):
        AmendmentRequest.model_validate(
            {"regulation_id": "not-a-uuid", "affected_section": "1", "amendment_type": "unknown"}
        )


def test_response_schemas_serialize_sqlalchemy_models(tmp_path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'responses.db'}")
    database.initialize()
    try:
        with database.session_factory() as session:
            (
                regulation,
                clause,
                analysis,
                obligation,
                conflict,
                architecture,
                policy,
                amendment,
                version,
            ) = _legal_graph(session)
            session.commit()
            session.expire(analysis, ["created_at", "updated_at"])

            assert RegulationResponse.model_validate(regulation).title == "Example Privacy Act"
            assert LegalClauseResponse.model_validate(clause).exact_text == clause.exact_text
            assert FeatureAnalysisResponse.model_validate(analysis).id == analysis.id
            assert ObligationResponse.model_validate(obligation).clause_id == clause.id
            conflict_response = ConflictResponse.model_validate(conflict)
            assert conflict_response.evidence_references[0].page_number == 8
            assert (
                ArchitectureSpecificationResponse.model_validate(architecture)
                .specification_json["components"][0]["encrypted"]
                is True
            )
            assert (
                FeatureAnalysisResponse.model_validate(analysis).created_at.utcoffset()
                == timedelta(0)
            )
            assert PolicySpecificationResponse.model_validate(policy).policy_name == "Encryption at rest"
            assert AmendmentResponse.model_validate(amendment).regulation_id == regulation.id
            assert AnalysisVersionResponse.model_validate(version).snapshot_json["status"] == "pending"
    finally:
        database.dispose()


def test_error_response_schema_matches_fastapi_error_shape() -> None:
    assert ErrorResponse.model_validate({"detail": "Invalid request."}).detail == "Invalid request."
    assert ErrorResponse.model_validate(
        {
            "detail": [
                {
                    "loc": ["body", "jurisdictions"],
                    "msg": "List should have at least 1 item",
                    "type": "too_short",
                    "input": [],
                }
            ]
        }
    ).detail[0].type == "too_short"


def test_invalid_analysis_request_is_rejected_with_422(tmp_path) -> None:
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'invalid-request.db'}",
            chroma_persist_directory=tmp_path / "chroma",
            document_storage_path=tmp_path / "documents",
        )
    )
    configure_test_admin(app)
    with TestClient(app) as client:
        response = client.post("/api/v1/analysis", json={})

    assert response.status_code == 422
    error = ErrorResponse.model_validate(response.json())
    assert isinstance(error.detail, list)
