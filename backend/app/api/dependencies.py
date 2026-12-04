"""Shared FastAPI dependencies."""

from fastapi import Request
from fastapi import Depends, HTTPException, status
from collections.abc import Generator
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.database import Database
from app.models.entities import AuthSession, User
from app.models.enums import UserRole
from app.services.auth import token_digest
from app.services.document_ingestion import DocumentIngestionService
from app.services.legal_analysis.workflow import LegalAnalysisWorkflow
from app.services.retrieval_service import RetrievalService
from app.services.vector_store import VectorStore

_bearer_scheme = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.database


def get_db_session(request: Request) -> Generator[Session, None, None]:
    session = request.app.state.database.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_current_auth_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: Session = Depends(get_db_session),
) -> AuthSession:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    auth_session = session.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == token_digest(credentials.credentials)
        )
    )
    now = datetime.now(timezone.utc)
    if (
        auth_session is None
        or auth_session.revoked_at is not None
        or auth_session.expires_at <= now
        or not auth_session.user.is_active
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The access token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth_session


def get_current_user(
    auth_session: AuthSession = Depends(get_current_auth_session),
) -> User:
    return auth_session.user


def get_admin_user(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access is required.",
        )
    return current_user


def get_vector_store(request: Request) -> VectorStore:
    return request.app.state.vector_store


def get_document_ingestion_service(request: Request) -> DocumentIngestionService:
    return request.app.state.document_ingestion_service


def get_retrieval_service(request: Request) -> RetrievalService:
    return request.app.state.retrieval_service


def get_legal_analysis_workflow(request: Request) -> LegalAnalysisWorkflow:
    return request.app.state.legal_analysis_workflow
