from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_reports_database_and_unconfigured_services(tmp_path) -> None:
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'health.db'}",
            chroma_persist_directory=tmp_path / "chroma",
        )
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database_status": "connected",
        "vector_database_status": "connected",
        "llm": {"provider": "none", "configured": False},
    }


def test_health_does_not_expose_provider_secret(tmp_path) -> None:
    secret = "test-key-not-for-response"
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'health-secret.db'}",
        chroma_persist_directory=tmp_path / "chroma",
        llm_provider="openai",
        openai_api_key=secret,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["llm"] == {"provider": "openai", "configured": True}
    assert secret not in response.text
