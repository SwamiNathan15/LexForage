"""Legal document ingestion and citation-verified semantic search endpoints."""

import logging
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import (
    get_admin_user,
    get_current_user,
    get_db_session,
    get_document_ingestion_service,
    get_retrieval_service,
)
from app.config import Settings
from app.api.dependencies import get_settings
from app.models.entities import LegalClause, Regulation, User
from app.models.workflows import RegulationDocument, RegulationSection
from app.schemas.requests import RegulationSearchRequest
from app.schemas.responses import (
    LegacyRegulationSummary,
    RegulationIngestionResponse,
    RegulationListResponse,
    RegulationResponse,
    RegulationSearchResponse,
)
from app.services.document_ingestion import (
    DocumentIngestionError,
    DocumentIngestionService,
    DuplicateRegulationVersionError,
    IngestionIndexingError,
    IngestionPersistenceError,
    InvalidDocumentError,
    UnsupportedDocumentTypeError,
)
from app.services.retrieval_service import (
    InvalidJurisdictionFilterError,
    RegulationFilterNotFoundError,
    RetrievalDatabaseError,
    RetrievalService,
)
from app.services.vector_store import VectorStoreError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["regulations"])


@router.post(
    "/regulations/ingest",
    response_model=RegulationIngestionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_regulation(
    jurisdiction: str = Form(min_length=1, max_length=120),
    file: UploadFile = File(...),
    title: str = Form(default="", max_length=500),
    document_version: str = Form(default="1.0", min_length=1, max_length=50),
    effective_date: date | None = Form(default=None),
    settings: Settings = Depends(get_settings),
    ingestion_service: DocumentIngestionService = Depends(
        get_document_ingestion_service
    ),
    _: User = Depends(get_admin_user),
) -> RegulationIngestionResponse:
    content = await file.read(settings.max_upload_size_bytes + 1)
    if len(content) > settings.max_upload_size_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Documents must be at most {settings.max_upload_size_bytes} bytes.",
        )
    try:
        outcome = await run_in_threadpool(
            ingestion_service.ingest,
            filename=file.filename or "",
            title=title,
            jurisdiction=jurisdiction,
            document_version=document_version,
            effective_date=effective_date,
            content=content,
        )
    except UnsupportedDocumentTypeError as error:
        raise HTTPException(status_code=415, detail=str(error)) from error
    except DuplicateRegulationVersionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IngestionIndexingError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except IngestionPersistenceError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except InvalidDocumentError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except DocumentIngestionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    regulation = outcome.regulation
    return RegulationIngestionResponse(
        regulation_id=regulation.id,
        id=regulation.id,
        title=regulation.title,
        jurisdiction=regulation.jurisdiction,
        document_version=regulation.version,
        ingestion_status=regulation.ingestion_status,
        total_pages=outcome.total_pages,
        total_clauses=outcome.total_clauses,
        indexed_clauses=outcome.indexed_clauses,
        unclassified_chunks=outcome.unclassified_chunks,
        warnings=outcome.warnings,
        source_filename=regulation.source_filename,
        content_type=outcome.content_type,
        section_count=outcome.total_clauses,
        filename=regulation.source_filename,
    )


@router.get("/regulations", response_model=RegulationListResponse)
def list_regulations(
    session: Session = Depends(get_db_session),
    _: User = Depends(get_current_user),
) -> RegulationListResponse:
    try:
        regulations = session.scalars(
            select(Regulation).order_by(Regulation.created_at.desc())
        ).all()
        legacy_documents = session.scalars(
            select(RegulationDocument).order_by(RegulationDocument.created_at.desc())
        ).all()
        section_counts = dict(
            session.execute(
                select(RegulationSection.document_id, func.count())
                .group_by(RegulationSection.document_id)
            ).all()
        )
    except SQLAlchemyError as error:
        logger.exception("Could not list ingested regulation documents")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not list regulation documents.",
        ) from error
    return RegulationListResponse(
        regulations=[
            RegulationResponse.model_validate(regulation)
            for regulation in regulations
        ],
        documents=[
            LegacyRegulationSummary(
                id=document.id,
                filename=document.filename,
                jurisdiction=document.jurisdiction,
                content_type=document.content_type,
                section_count=section_counts.get(document.id, 0),
                created_at=document.created_at,
            )
            for document in legacy_documents
        ],
        total=len(regulations),
    )


@router.get(
    "/regulations/{regulation_id}",
    response_model=RegulationResponse | LegacyRegulationSummary,
)
def get_regulation(
    regulation_id: UUID,
    session: Session = Depends(get_db_session),
    _: User = Depends(get_current_user),
) -> RegulationResponse | LegacyRegulationSummary:
    try:
        regulation = session.get(Regulation, regulation_id)
        legacy_document = (
            session.get(RegulationDocument, str(regulation_id))
            if regulation is None
            else None
        )
        legacy_section_count = (
            len(legacy_document.sections) if legacy_document is not None else 0
        )
    except SQLAlchemyError as error:
        logger.exception("Could not retrieve regulation %s", regulation_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not retrieve regulation metadata.",
        ) from error
    if regulation is not None:
        return RegulationResponse.model_validate(regulation)
    if legacy_document is None:
        raise HTTPException(status_code=404, detail="Regulation document not found.")
    return LegacyRegulationSummary(
        id=regulation_id,
        filename=legacy_document.filename,
        jurisdiction=legacy_document.jurisdiction,
        content_type=legacy_document.content_type,
        section_count=legacy_section_count,
        created_at=legacy_document.created_at,
    )


@router.get("/regulations/{regulation_id}/sections")
def get_regulation_sections(
    regulation_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db_session),
    _: User = Depends(get_current_user),
) -> dict[str, object]:
    try:
        regulation = session.get(Regulation, regulation_id)
        if regulation is None:
            legacy_document = session.get(RegulationDocument, str(regulation_id))
            if legacy_document is None:
                raise HTTPException(
                    status_code=404,
                    detail="Regulation document not found.",
                )
            all_sections = legacy_document.sections
            sections = [
                {
                    "id": section.id,
                    "section_number": None,
                    "subsection_number": None,
                    "title": section.title,
                    "exact_text": section.text,
                    "text": section.text,
                    "page_number": None,
                }
                for section in all_sections[offset : offset + limit]
            ]
            return {
                "regulation_id": str(regulation_id),
                "sections": sections,
                "total": len(all_sections),
                "offset": offset,
                "limit": limit,
            }

        total = session.scalar(
            select(func.count()).select_from(LegalClause).where(
                LegalClause.regulation_id == regulation_id
            )
        ) or 0
        clauses = session.scalars(
            select(LegalClause)
            .where(LegalClause.regulation_id == regulation_id)
            .order_by(LegalClause.section_number, LegalClause.subsection_number, LegalClause.id)
            .offset(offset)
            .limit(limit)
        ).all()
    except SQLAlchemyError as error:
        logger.exception("Could not list clauses for regulation %s", regulation_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not list legal clauses.",
        ) from error
    return {
        "regulation_id": str(regulation_id),
        "sections": [
            {
                "id": str(clause.id),
                "regulation_id": str(clause.regulation_id),
                "clause_id": clause.clause_id,
                "section_number": clause.section_number,
                "subsection_number": clause.subsection_number,
                "title": clause.section_number or "Unclassified",
                "exact_text": clause.exact_text,
                "text": clause.exact_text,
                "page_number": clause.page_number,
                "content_hash": clause.content_hash,
                "version": clause.version,
            }
            for clause in clauses
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.post(
    "/regulations/search",
    response_model=RegulationSearchResponse,
    responses={
        404: {"description": "A requested regulation ID does not exist."},
        422: {"description": "A jurisdiction filter is invalid."},
        503: {"description": "Retrieval storage is unavailable."},
    },
)
async def search_regulations(
    request: RegulationSearchRequest,
    settings: Settings = Depends(get_settings),
    retrieval_service: RetrievalService = Depends(get_retrieval_service),
    _: User = Depends(get_current_user),
) -> RegulationSearchResponse:
    fields_set = request.model_fields_set
    try:
        return await run_in_threadpool(
            retrieval_service.retrieve_relevant_clauses,
            feature_description=request.query,
            jurisdictions=request.jurisdictions,
            regulation_ids=request.regulation_ids,
            top_k=(
                request.top_k
                if "top_k" in fields_set
                else settings.retrieval_default_top_k
            ),
            minimum_relevance=(
                request.minimum_relevance
                if "minimum_relevance" in fields_set
                else settings.retrieval_min_relevance
            ),
        )
    except InvalidJurisdictionFilterError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except RegulationFilterNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RetrievalDatabaseError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except VectorStoreError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
