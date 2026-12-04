import json
from collections.abc import Mapping
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.config import Settings
from app.main import create_app
from app.models.entities import Analysis, Conflict, LegalClause, Obligation, User
from app.models.enums import UserRole
from app.prompts.legal_analysis import (
    CONFLICT_DETECTION_PROMPT,
    FEATURE_ANALYSIS_PROMPT,
    OBLIGATION_EXTRACTION_PROMPT,
)
from app.schemas.legal_analysis import (
    ConflictDetectionOutput,
    ExtractedObligation,
    PotentialConflictCandidate,
)
from app.schemas.requests import LegalAnalysisRequest
from app.services.legal_analysis.citation_validator import (
    DeterministicCitationValidator,
)
from app.services.vector_store import VectorStore
from tests.fakes import FakeEmbeddingModel
from tests.auth_helpers import TEST_ADMIN_ID, configure_test_admin

SYNTHETIC_LAWS = (
    (
        "Synthetic India Patient Data Act",
        "India",
        "Section 5\nControllers must store patient health data exclusively in India.\n",
    ),
    (
        "Synthetic EU Patient Data Regulation",
        "European Union",
        "Article 8\nControllers must store patient health data in approved EU systems.\n",
    ),
)


class ScriptedJsonLLM:
    def __init__(
        self,
        *,
        conflict_mode: str = "conditional",
        invalid_obligation_source: bool = False,
    ) -> None:
        self.conflict_mode = conflict_mode
        self.invalid_obligation_source = invalid_obligation_source
        self.prompts: list[str] = []

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, object],
    ) -> str:
        self.prompts.append(system_prompt)
        if system_prompt == FEATURE_ANALYSIS_PROMPT:
            response = {
                "feature_name": "Shared Patient Data Vault",
                "product_functionality": "Stores patient health data.",
                "data_collected": ["patient health data"],
                "data_processing_activities": ["storage"],
                "storage_locations": ["Unknown"],
                "data_sharing_behavior": ["Unknown"],
                "affected_user_types": ["patients", "hospital staff"],
                "potential_regulatory_concerns": ["cross-border data handling"],
            }
        elif system_prompt == OBLIGATION_EXTRACTION_PROMPT:
            evidence = user_payload.get("retrieved_evidence", [])
            assert isinstance(evidence, list)
            response_obligations = []
            for item in evidence:
                assert isinstance(item, dict)
                response_obligations.append(
                    {
                        "source_clause_id": (
                            str(uuid4())
                            if self.invalid_obligation_source
                            else item["clause_id"]
                        ),
                        "obligation_summary": (
                            f"Store data under the rules in {item['jurisdiction']}."
                        ),
                        "obligated_entity": "Controller",
                        "action_required": "Store patient health data.",
                        "applicability_conditions": [],
                        "obligation_type": "requirement",
                        "obligation_nature": "mandatory",
                    }
                )
            response = {"obligations": response_obligations}
        elif system_prompt == CONFLICT_DETECTION_PROMPT:
            if self.conflict_mode == "none":
                response = {
                    "assessment": "no_conflicts_detected",
                    "findings": [],
                }
            else:
                pairs = user_payload.get("candidate_pairs", [])
                assert isinstance(pairs, list) and pairs
                pair = pairs[0]
                assert isinstance(pair, dict)
                left = pair["obligation_a"]
                right = pair["obligation_b"]
                assert isinstance(left, dict) and isinstance(right, dict)
                response = {
                    "assessment": "conflicts_detected",
                    "findings": [
                        {
                            "conflict_type": "conditional",
                            "conflict_category": "data_transfer",
                            "obligation_a_id": left["obligation_id"],
                            "obligation_b_id": right["obligation_id"],
                            "explanation": (
                                "The duties may be incompatible if a single "
                                "non-segregated storage region is required."
                            ),
                            "evidence_clause_ids": [
                                left["source_clause_id"],
                                right["source_clause_id"],
                            ],
                            "severity": "medium",
                            "confidence": 0.68,
                            "conditions": ["A single shared storage region is mandatory."],
                            "technical_implications": (
                                "Region-specific storage may need to be evaluated."
                            ),
                        }
                    ],
                }
        else:
            raise AssertionError("Unexpected analysis prompt.")
        return json.dumps(response)


def _client(tmp_path, llm: ScriptedJsonLLM) -> tuple[TestClient, object]:
    embeddings = FakeEmbeddingModel()
    vector_store = VectorStore(
        persist_directory=tmp_path / "chroma",
        collection_name="synthetic_phase4_test",
        embedding_model_name="synthetic-hash-model",
        embedding_backend=embeddings,
    )
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'analysis.db'}",
            chroma_persist_directory=tmp_path / "chroma",
            document_storage_path=tmp_path / "documents",
            retrieval_min_relevance=0.1,
        ),
        vector_store=vector_store,
        analysis_llm=llm,
    )
    configure_test_admin(app)
    return TestClient(app), app


def _upload_synthetic_laws(client: TestClient) -> None:
    for title, jurisdiction, text in SYNTHETIC_LAWS:
        response = client.post(
            "/api/v1/regulations/ingest",
            data={
                "title": title,
                "jurisdiction": jurisdiction,
                "document_version": "test-1",
            },
            files={
                "file": (
                    f"{jurisdiction}.txt",
                    text.encode("utf-8"),
                    "text/plain",
                )
            },
        )
        assert response.status_code == 201


def _analysis_request() -> dict[str, object]:
    return {
        "product_name": "Synthetic Shared Patient Data Vault",
        "feature_description": (
            "The product stores patient health data in one shared global database "
            "for hospitals in India and the European Union."
        ),
        "target_jurisdictions": ["India", "European Union"],
    }


def test_langgraph_analysis_persists_sources_obligations_conflicts_and_gets(
    tmp_path,
) -> None:
    llm = ScriptedJsonLLM()
    client, app = _client(tmp_path, llm)
    with client:
        _upload_synthetic_laws(client)
        response = client.post("/api/v1/analysis", json=_analysis_request())
        assert response.status_code == 201, response.text
        result = response.json()

        assert result["analysis_status"] == "completed"
        assert result["citation_validation"]["status"] == "valid"
        assert result["citation_validation"]["validated_citation_count"] == 2
        assert result["feature_analysis"]["product_name"] == _analysis_request()["product_name"]
        assert result["feature_analysis"]["relevant_jurisdictions"] == [
            "India",
            "European Union",
        ]
        assert len(result["obligations"]) == 2
        assert {item["obligation_nature"] for item in result["obligations"]} == {
            "mandatory"
        }
        assert {
            item["section_reference"] for item in result["obligations"]
        } == {"Section 5", "Article 8"}
        assert all(item["exact_legal_text"] for item in result["obligations"])

        assert len(result["conflicts"]) == 1
        finding = result["conflicts"][0]
        assert finding["conflict_type"] == "conditional"
        assert finding["conflict_status"] == "potential"
        assert len(finding["evidence"]) == 2
        assert all("patient health data" in item["exact_text"] for item in finding["evidence"])

        analysis_id = result["analysis_id"]
        assert client.get(f"/api/v1/analysis/{analysis_id}").json() == result
        conflicts = client.get(
            f"/api/v1/analysis/{analysis_id}/conflicts"
        ).json()
        assert conflicts["conflicts"] == result["conflicts"]
        assert conflicts["conflict_assessment_status"] == "conflicts_detected"

        with app.state.database.session_factory() as session:
            parsed_analysis_id = UUID(analysis_id)
            analysis = session.get(Analysis, parsed_analysis_id)
            assert analysis is not None
            assert analysis.owner_id == TEST_ADMIN_ID
            assert analysis.citation_validation_status == "valid"
            assert analysis.feature_analysis_json is not None
            obligations = session.query(Obligation).filter_by(
                analysis_id=parsed_analysis_id
            ).all()
            persisted_conflicts = session.query(Conflict).filter_by(
                analysis_id=parsed_analysis_id
            ).all()
            assert len(obligations) == 2
            assert len(persisted_conflicts) == 1
            assert persisted_conflicts[0].conditions
            assert all(
                obligation.exact_legal_text
                == session.get(LegalClause, obligation.clause_id).exact_text
                for obligation in obligations
            )

        with app.state.database.session_factory() as session:
            analyst = User(
                email="different-analyst@example.test",
                password_hash="test-only-hash",
                role=UserRole.ANALYST,
                is_active=True,
            )
            session.add(analyst)
            session.commit()
        app.dependency_overrides[get_current_user] = lambda: analyst
        assert client.get(f"/api/v1/analysis/{analysis_id}").status_code == 404
        assert (
            client.get(f"/api/v1/analysis/{analysis_id}/conflicts").status_code
            == 404
        )

    assert FEATURE_ANALYSIS_PROMPT in llm.prompts
    assert OBLIGATION_EXTRACTION_PROMPT in llm.prompts
    assert CONFLICT_DETECTION_PROMPT in llm.prompts


def test_no_conflict_result_is_empty_but_complete(tmp_path) -> None:
    client, _ = _client(tmp_path, ScriptedJsonLLM(conflict_mode="none"))
    with client:
        _upload_synthetic_laws(client)
        response = client.post("/api/v1/analysis", json=_analysis_request())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["analysis_status"] == "completed"
    assert body["conflict_assessment_status"] == "no_conflicts_detected"
    assert body["conflicts"] == []


def test_invalid_obligation_citation_is_withheld_and_requires_review(tmp_path) -> None:
    llm = ScriptedJsonLLM(invalid_obligation_source=True)
    client, app = _client(tmp_path, llm)
    with client:
        _upload_synthetic_laws(client)
        response = client.post("/api/v1/analysis", json=_analysis_request())
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["analysis_status"] == "requires_review"
        assert body["citation_validation"]["status"] == "invalid"
        assert body["citation_validation"]["errors"]
        assert body["obligations"] == []
        assert body["conflicts"] == []
        saved = client.get(f"/api/v1/analysis/{body['analysis_id']}").json()
        assert saved["analysis_status"] == "requires_review"
        with app.state.database.session_factory() as session:
            assert (
                session.query(Obligation)
                .filter_by(analysis_id=UUID(body["analysis_id"]))
                .count()
                == 0
            )


def test_no_retrieved_law_returns_persisted_insufficient_evidence(tmp_path) -> None:
    llm = ScriptedJsonLLM()
    client, _ = _client(tmp_path, llm)
    with client:
        response = client.post(
            "/api/v1/analysis",
            json={
                **_analysis_request(),
                "target_jurisdictions": ["NoCorpus"],
            },
        )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["analysis_status"] == "insufficient_evidence"
    assert body["citation_validation"]["status"] == "not_applicable"
    assert body["obligations"] == []
    assert body["conflicts"] == []
    saved = client.get(f"/api/v1/analysis/{body['analysis_id']}").json()
    assert saved == body
    assert body["insufficient_evidence_reason"]
    assert llm.prompts == [FEATURE_ANALYSIS_PROMPT]


def test_analysis_request_validation_and_legacy_payload_compatibility(tmp_path) -> None:
    client, _ = _client(tmp_path, ScriptedJsonLLM())
    with client:
        invalid = client.post(
            "/api/v1/analysis",
            json={
                "product_name": "Missing jurisdiction",
                "feature_description": "Stores patient data.",
            },
        )
        assert invalid.status_code == 422

        legacy = client.post(
            "/api/v1/analysis",
            json={
                "feature": "A customer profile management feature",
                "jurisdictions": ["Exampleland"],
                "requirements": {
                    "code_quality": "Maintain clean software code quality",
                    "security": "Protect personal data with encryption",
                    "efficiency": "Efficient data processing",
                    "accessibility": "Support keyboard navigation and screen readers",
                },
            },
        )
    assert legacy.status_code == 201
    assert legacy.json()["feature"] == "A customer profile management feature"


def test_deterministic_citation_validator_rejects_changed_source_quote(tmp_path) -> None:
    client, app = _client(tmp_path, ScriptedJsonLLM())
    with client:
        _upload_synthetic_laws(client)
        evidence = app.state.retrieval_service.retrieve_relevant_clauses(
            "patient health data storage",
            ["India"],
        ).results
        assert evidence
        tampered = evidence[0].model_copy(update={"exact_text": "Fabricated quotation."})
        with app.state.database.session_factory() as session:
            outcome = DeterministicCitationValidator().validate(
                session,
                [tampered],
                [],
                ConflictDetectionOutput(assessment="no_conflicts_detected"),
            )
    assert outcome.result.status == "invalid"
    assert any(error.code == "source_mismatch" for error in outcome.result.errors)


def test_citation_validator_rejects_conflict_with_same_regulation_sources(tmp_path) -> None:
    client, app = _client(tmp_path, ScriptedJsonLLM())
    with client:
        _upload_synthetic_laws(client)
        evidence = app.state.retrieval_service.retrieve_relevant_clauses(
            "patient health data storage",
            ["India", "European Union"],
        ).results
        assert evidence
        first_source_id = str(evidence[0].clause_id)
        first = ExtractedObligation(
            id=uuid4(),
            source_clause_id=first_source_id,
            obligation_summary="Store health data.",
            obligated_entity="Controller",
            action_required="Store data.",
            obligation_type="requirement",
            obligation_nature="mandatory",
        )
        second = first.model_copy(update={"id": uuid4()})
        conflict = PotentialConflictCandidate(
            conflict_type="direct",
            conflict_category="data_transfer",
            obligation_a_id=str(first.id),
            obligation_b_id=str(second.id),
            explanation="These duties may conflict.",
            evidence_clause_ids=[first_source_id],
            severity="medium",
            confidence=0.5,
            technical_implications="Review storage configuration.",
        )
        with app.state.database.session_factory() as session:
            outcome = DeterministicCitationValidator().validate(
                session,
                evidence,
                [first, second],
                ConflictDetectionOutput(
                    assessment="conflicts_detected",
                    findings=[conflict],
                ),
            )
    assert outcome.result.status == "invalid"
    assert any(
        error.code == "conflict_sources_not_distinct"
        for error in outcome.result.errors
    )


def test_legal_analysis_request_is_typed() -> None:
    request = LegalAnalysisRequest.model_validate(_analysis_request())
    assert request.product_name == _analysis_request()["product_name"]
    with pytest.raises(ValueError):
        LegalAnalysisRequest.model_validate(
            {**_analysis_request(), "regulation_ids": ["not-a-uuid"]}
        )
