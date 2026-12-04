from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app.config import Settings
from app.main import create_app
from app.services.vector_store import VectorStore
from tests.fakes import FakeEmbeddingModel
from tests.auth_helpers import configure_test_admin


def _client(tmp_path) -> TestClient:
    vector_store = VectorStore(
        persist_directory=tmp_path / "chroma",
        collection_name="synthetic_legal_test_clauses",
        embedding_model_name="synthetic-test-hash-embeddings",
        embedding_backend=FakeEmbeddingModel(),
    )
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'workflows.db'}",
            chroma_persist_directory=tmp_path / "chroma",
            document_storage_path=tmp_path / "documents",
        ),
        vector_store=vector_store,
    )
    configure_test_admin(app)
    return TestClient(app)


def _analysis_payload() -> dict:
    return {
        "feature": "A customer profile management feature",
        "jurisdictions": ["Exampleland"],
        "requirements": {
            "code_quality": "Maintain clean software code quality",
            "security": "Protect personal data with encryption",
            "efficiency": "Efficient data processing",
            "accessibility": "Support keyboard navigation and screen readers",
        },
    }


def test_workflow_endpoints_persist_and_return_analysis_results(tmp_path) -> None:
    text = (
        "Section 1. Security\nPersonal data encryption is required.\n\n"
        "Section 2. Accessibility\nKeyboard navigation and screen readers are required."
    )
    with _client(tmp_path) as client:
        uploaded = client.post(
            "/api/v1/regulations/ingest",
            data={"jurisdiction": "Exampleland"},
            files={"file": ("statute.txt", text.encode(), "text/plain")},
        )
        assert uploaded.status_code == 201
        document = uploaded.json()
        assert document["section_count"] == 2

        assert client.get("/api/v1/regulations").json()["documents"][0]["id"] == document["id"]
        assert client.get(f"/api/v1/regulations/{document['id']}").status_code == 200
        sections = client.get(
            f"/api/v1/regulations/{document['id']}/sections"
        ).json()["sections"]
        assert len(sections) == 2

        created = client.post("/api/v1/analysis", json=_analysis_payload())
        assert created.status_code == 201
        analysis = created.json()
        analysis_id = analysis["id"]
        assert {item["dimension"] for item in analysis["conflicts"]} == {
            "security",
            "accessibility",
        }
        assert "does not determine legal conflicts" in analysis["disclaimer"]

        assert client.get(f"/api/v1/analysis/{analysis_id}").json() == analysis
        conflicts = client.get(f"/api/v1/analysis/{analysis_id}/conflicts").json()
        assert len(conflicts["conflicts"]) == 2
        assert len(conflicts["matrix"]) == 4
        assert {
            cell["dimension"]: cell["status"] for cell in conflicts["matrix"]
        }["efficiency"] == "no_keyword_overlap_found"
        assert client.get(
            f"/api/v1/analysis/{analysis_id}/architecture"
        ).json()["quality_requirements"] == _analysis_payload()["requirements"]
        assert len(
            client.get(f"/api/v1/analysis/{analysis_id}/policies").json()["policies"]
        ) == 4
        assert client.get(f"/api/v1/reports/{analysis_id}").json() == analysis
        pdf = client.get(f"/api/v1/reports/{analysis_id}/pdf")
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF-")

        amendment = client.post(
            "/api/v1/amendments/simulate",
            json={
                "analysis_id": analysis_id,
                "jurisdiction": "Exampleland",
                "amendment_text": "Personal data encryption requirements are expanded.",
            },
        )
        assert amendment.status_code == 201
        amendment_body = amendment.json()
        assert amendment_body["impact"]["matched_dimensions"] == ["security"]
        assert client.get(
            f"/api/v1/amendments/{amendment_body['id']}"
        ).json()["impact"] == amendment_body["impact"]


def test_regulation_upload_validation_and_missing_resources(tmp_path) -> None:
    with _client(tmp_path) as client:
        invalid = client.post(
            "/api/v1/regulations/ingest",
            data={"jurisdiction": "Exampleland"},
            files={"file": ("statute.exe", b"nope", "application/octet-stream")},
        )
        assert invalid.status_code == 415
        assert client.get("/api/v1/analysis/missing").status_code == 404
        assert client.get("/api/v1/regulations/missing").status_code == 422
        assert (
            client.get(f"/api/v1/regulations/{uuid4()}").status_code == 404
        )
        assert client.get("/api/v1/amendments/missing").status_code == 404
        assert client.get("/api/v1/reports/missing").status_code == 404


def test_pdf_regulation_upload_extracts_text(tmp_path) -> None:
    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer)
    pdf.drawString(72, 720, "Section 1. Security")
    pdf.drawString(72, 700, "Personal data encryption is required.")
    pdf.save()

    with _client(tmp_path) as client:
        response = client.post(
            "/api/v1/regulations/ingest",
            data={"jurisdiction": "Exampleland"},
            files={"file": ("statute.pdf", pdf_buffer.getvalue(), "application/pdf")},
        )

    assert response.status_code == 201
    assert response.json()["content_type"] == "application/pdf"
