from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.workflows import AnalysisRecord
from app.services.vector_store import VectorStore
from tests.fakes import FakeEmbeddingModel

ADMIN_EMAIL = "owner@example.test"
ADMIN_PASSWORD = "Secure-test-password-781"


def _client(tmp_path) -> tuple[TestClient, object]:
    vector_store = VectorStore(
        persist_directory=tmp_path / "chroma",
        collection_name="auth_test_legal_clauses",
        embedding_model_name="synthetic-auth-test",
        embedding_backend=FakeEmbeddingModel(),
    )
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'auth.db'}",
            chroma_persist_directory=tmp_path / "chroma",
            document_storage_path=tmp_path / "documents",
            bootstrap_admin_email=ADMIN_EMAIL,
            bootstrap_admin_password=ADMIN_PASSWORD,
        ),
        vector_store=vector_store,
    )
    return TestClient(app), app


def _login(client: TestClient, email: str, password: str) -> tuple[str, dict]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    return result["access_token"], result["user"]


def _analysis_payload(feature: str) -> dict:
    return {
        "feature": feature,
        "jurisdictions": ["Testland"],
        "requirements": {
            "code_quality": "Readable code",
            "security": "Protect private data",
            "efficiency": "Avoid unnecessary work",
            "accessibility": "Support keyboard use",
        },
    }


def test_login_is_required_and_access_tokens_can_be_revoked(tmp_path) -> None:
    client, _ = _client(tmp_path)
    with client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert "password" not in health.text.casefold()
        assert client.get("/api/v1/regulations").status_code == 401
        assert client.post(
            "/api/v1/analysis",
            json=_analysis_payload("Unauthenticated analysis"),
        ).status_code == 401
        assert client.post(
            "/api/v1/regulations/search",
            json={
                "query": "synthetic query",
                "jurisdictions": ["Testland"],
                "regulation_ids": [],
                "top_k": 5,
                "minimum_relevance": 0.1,
            },
        ).status_code == 401
        assert client.get("/api/v1/analysis/unknown").status_code == 401
        assert client.get("/api/v1/analysis/unknown/conflicts").status_code == 401
        assert client.get("/api/v1/analysis/unknown/architecture").status_code == 401
        assert client.get("/api/v1/analysis/unknown/policies").status_code == 401
        assert client.post(
            "/api/v1/amendments/simulate",
            json={
                "analysis_id": "unknown",
                "amendment_text": "Synthetic amendment text",
            },
        ).status_code == 401
        assert client.get("/api/v1/amendments/unknown").status_code == 401
        assert client.get("/api/v1/reports/unknown").status_code == 401
        assert client.get("/api/v1/reports/unknown/pdf").status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": "incorrect-password"},
        ).status_code == 401

        token, user = _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        login_response = client.post(
            "/api/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        )
        assert login_response.headers["cache-control"] == "no-store"
        assert user["role"] == "admin"
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
        assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        assert client.get("/api/v1/regulations", headers=headers).status_code == 401


def test_admin_manages_accounts_and_analysis_records_are_owner_scoped(tmp_path) -> None:
    client, app = _client(tmp_path)
    with client:
        admin_token, _ = _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        created_user = client.post(
            "/api/v1/auth/users",
            headers=admin_headers,
            json={
                "email": "analyst@example.test",
                "password": "Analyst-test-password-992",
                "role": "analyst",
            },
        )
        assert created_user.status_code == 201, created_user.text
        analyst_id = created_user.json()["id"]
        analyst_token, _ = _login(
            client,
            "analyst@example.test",
            "Analyst-test-password-992",
        )
        analyst_headers = {"Authorization": f"Bearer {analyst_token}"}

        assert client.get("/api/v1/auth/users", headers=analyst_headers).status_code == 403
        assert client.post(
            "/api/v1/regulations/ingest",
            headers=analyst_headers,
            data={"jurisdiction": "Testland"},
            files={"file": ("law.txt", b"Section 1\nSynthetic legal text", "text/plain")},
        ).status_code == 403

        admin_analysis = client.post(
            "/api/v1/analysis",
            headers=admin_headers,
            json=_analysis_payload("admin feature"),
        )
        analyst_analysis = client.post(
            "/api/v1/analysis",
            headers=analyst_headers,
            json=_analysis_payload("analyst feature"),
        )
        assert admin_analysis.status_code == 201
        assert analyst_analysis.status_code == 201
        admin_analysis_id = admin_analysis.json()["id"]
        analyst_analysis_id = analyst_analysis.json()["id"]

        assert client.get(
            f"/api/v1/analysis/{admin_analysis_id}",
            headers=analyst_headers,
        ).status_code == 404
        assert client.get(
            f"/api/v1/analysis/{analyst_analysis_id}",
            headers=admin_headers,
        ).status_code == 200

        ownerless_id = str(uuid4())
        with app.state.database.session_factory() as session:
            session.add(
                AnalysisRecord(
                    id=ownerless_id,
                    feature="pre-ownership legacy analysis",
                    jurisdictions_json='["Testland"]',
                    requirements_json="{}",
                    result_json='{"id":"legacy","status":"completed"}',
                )
            )
            session.commit()
        assert client.get(
            f"/api/v1/analysis/{ownerless_id}",
            headers=analyst_headers,
        ).status_code == 404
        assert client.get(
            f"/api/v1/analysis/{ownerless_id}",
            headers=admin_headers,
        ).status_code == 200

        disabled = client.patch(
            f"/api/v1/auth/users/{analyst_id}/status",
            headers=admin_headers,
            json={"is_active": False},
        )
        assert disabled.status_code == 200
        assert client.get(
            "/api/v1/auth/me",
            headers=analyst_headers,
        ).status_code == 401


def test_password_change_revokes_sessions_and_rejects_the_old_password(tmp_path) -> None:
    client, _ = _client(tmp_path)
    with client:
        token, _ = _login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
        headers = {"Authorization": f"Bearer {token}"}
        assert client.put(
            "/api/v1/auth/password",
            headers=headers,
            json={
                "current_password": "incorrect-password",
                "new_password": "New-secure-test-password-781",
            },
        ).status_code == 400
        changed = client.put(
            "/api/v1/auth/password",
            headers=headers,
            json={
                "current_password": ADMIN_PASSWORD,
                "new_password": "New-secure-test-password-781",
            },
        )
        assert changed.status_code == 204
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
        ).status_code == 401
        assert client.post(
            "/api/v1/auth/login",
            json={
                "email": ADMIN_EMAIL,
                "password": "New-secure-test-password-781",
            },
        ).status_code == 200
