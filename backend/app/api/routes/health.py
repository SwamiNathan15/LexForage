"""Service health endpoint."""

from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel

from app.api.dependencies import get_database, get_settings, get_vector_store
from app.config import Settings
from app.models.database import Database
from app.services.vector_store import VectorStore

router = APIRouter(tags=["health"])


class LLMHealth(BaseModel):
    provider: str
    configured: bool


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded"]
    database_status: Literal["connected", "disconnected"]
    vector_database_status: Literal["not_configured", "connected", "disconnected"]
    llm: LLMHealth


@router.get("/health", response_model=HealthResponse)
def get_health(
    response: Response,
    settings: Settings = Depends(get_settings),
    database: Database = Depends(get_database),
    vector_store: VectorStore = Depends(get_vector_store),
) -> HealthResponse:
    database_available = database.is_available()
    vector_database_available = vector_store.is_available()
    overall_status = (
        "healthy" if database_available and vector_database_available else "degraded"
    )
    if overall_status == "degraded":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status=overall_status,
        database_status="connected" if database_available else "disconnected",
        vector_database_status=(
            "connected" if vector_database_available else "disconnected"
        ),
        llm=LLMHealth(provider=settings.llm_provider, configured=settings.llm_configured),
    )
