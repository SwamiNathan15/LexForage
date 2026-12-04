"""FastAPI application factory."""

import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.routes.auth import router as auth_router
from app.api.routes.legal_knowledge_base import router as legal_knowledge_base_router
from app.api.routes.workflows import router as workflows_router
from app.config import Settings, get_settings
from app.models.database import Database
from app.services.document_ingestion import DocumentIngestionService
from app.services.auth import bootstrap_admin
from app.services.legal_analysis.llm import ConfiguredJsonLLM, JsonLLM
from app.services.legal_analysis.workflow import LegalAnalysisWorkflow
from app.services.retrieval_service import RetrievalService
from app.services.vector_store import VectorStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    vector_store: VectorStore | None = None,
    analysis_llm: JsonLLM | None = None,
) -> FastAPI:
    app_settings = settings or get_settings()
    database = Database(app_settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        logger.info("Initializing application database")
        database.initialize()
        bootstrap_admin(
            database.session_factory,
            app_settings.bootstrap_admin_email,
            (
                app_settings.bootstrap_admin_password.get_secret_value()
                if app_settings.bootstrap_admin_password is not None
                else None
            ),
        )
        legal_vector_store = vector_store or VectorStore(
            persist_directory=app_settings.chroma_persist_directory,
            collection_name=app_settings.chroma_collection_name,
            embedding_model_name=app_settings.embedding_model_name,
        )
        app.state.vector_store = legal_vector_store
        app.state.document_ingestion_service = DocumentIngestionService(
            session_factory=database.session_factory,
            vector_store=legal_vector_store,
            storage_path=app_settings.document_storage_path,
            max_upload_size_bytes=app_settings.max_upload_size_bytes,
        )
        app.state.retrieval_service = RetrievalService(
            vector_store=legal_vector_store,
            session_factory=database.session_factory,
            default_top_k=app_settings.retrieval_default_top_k,
            default_minimum_relevance=app_settings.retrieval_min_relevance,
        )
        app.state.legal_analysis_workflow = LegalAnalysisWorkflow(
            llm=analysis_llm or ConfiguredJsonLLM(app_settings),
            retrieval_service=app.state.retrieval_service,
            session_factory=database.session_factory,
        )
        try:
            yield
        finally:
            database.dispose()

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        description="Cross-jurisdictional regulatory conflict analysis API.",
        lifespan=lifespan,
    )
    application.state.settings = app_settings
    application.state.database = database
    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health_router, prefix=app_settings.api_prefix)
    application.include_router(auth_router, prefix=app_settings.api_prefix)
    application.include_router(legal_knowledge_base_router, prefix=app_settings.api_prefix)
    application.include_router(workflows_router, prefix=app_settings.api_prefix)
    return application


app = create_app()
