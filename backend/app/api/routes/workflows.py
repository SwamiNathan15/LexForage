"""Regulation ingestion, analysis, amendment, and reporting endpoints."""

import json
import logging
from datetime import timezone
from html import escape
from io import BytesIO
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import (
    get_database,
    get_db_session,
    get_current_user,
    get_legal_analysis_workflow,
)
from app.models.database import Database
from app.models.entities import Analysis, User
from app.models.enums import UserRole
from app.models.workflows import (
    AmendmentRecord,
    AnalysisRecord,
    RegulationDocument,
    RegulationSection,
)
from app.schemas.legal_analysis import (
    Phase4AnalysisResponse,
)
from app.schemas.requests import LegalAnalysisRequest
from app.services.analysis import DISCLAIMER, build_analysis_result, find_clause_matches
from app.services.legal_analysis.citation_validator import CitationValidationDatabaseError
from app.services.legal_analysis.llm import (
    LLMConfigurationError,
    LLMOutputError,
    LLMProviderError,
)
from app.services.legal_analysis.persistence import (
    conflicts_response,
    load_phase4_analysis,
)
from app.services.legal_analysis.workflow import LegalAnalysisWorkflow
from app.services.retrieval_service import (
    RegulationFilterNotFoundError,
    RetrievalDatabaseError,
)
from app.services.vector_store import VectorStoreError

router = APIRouter()
logger = logging.getLogger(__name__)
MAX_TEXT_LENGTH = 10_000
DIMENSIONS = ("code_quality", "security", "efficiency", "accessibility")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QualityRequirements(StrictModel):
    code_quality: str = Field(min_length=1, max_length=2_000)
    security: str = Field(min_length=1, max_length=2_000)
    efficiency: str = Field(min_length=1, max_length=2_000)
    accessibility: str = Field(min_length=1, max_length=2_000)


class AnalysisRequest(StrictModel):
    feature: str = Field(min_length=1, max_length=MAX_TEXT_LENGTH)
    jurisdictions: list[str] = Field(min_length=1, max_length=20)
    requirements: QualityRequirements


class AmendmentRequest(StrictModel):
    analysis_id: str = Field(min_length=1, max_length=36)
    amendment_text: str = Field(min_length=1, max_length=MAX_TEXT_LENGTH)
    jurisdiction: str | None = Field(default=None, min_length=1, max_length=120)


def _created_at(value) -> str:
    created_at = value
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.isoformat()


def _get_analysis(
    session: Session,
    analysis_id: str,
    current_user: User,
) -> tuple[AnalysisRecord, dict]:
    record = session.get(AnalysisRecord, analysis_id)
    if record is None or (
        current_user.role != UserRole.ADMIN and record.owner_id != current_user.id
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis not found.")
    return record, json.loads(record.result_json)


@router.post(
    "/analysis",
    status_code=status.HTTP_201_CREATED,
    tags=["analysis"],
    response_model=Phase4AnalysisResponse | dict[str, object],
)
async def create_analysis(
    request: AnalysisRequest | LegalAnalysisRequest,
    database: Database = Depends(get_database),
    workflow: LegalAnalysisWorkflow = Depends(get_legal_analysis_workflow),
    current_user: User = Depends(get_current_user),
) -> Phase4AnalysisResponse | dict[str, object]:
    if isinstance(request, LegalAnalysisRequest):
        try:
            return await workflow.run(request, owner_id=current_user.id)
        except LLMConfigurationError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(error),
            ) from error
        except (LLMProviderError, LLMOutputError) as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(error),
            ) from error
        except RegulationFilterNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (RetrievalDatabaseError, CitationValidationDatabaseError, VectorStoreError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The analysis could not access a required data service.",
            ) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except SQLAlchemyError as error:
            logger.exception("Could not complete analysis persistence")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The analysis could not be persisted.",
            ) from error
    return await run_in_threadpool(
        _create_legacy_analysis,
        request,
        database.session_factory,
        owner_id=current_user.id,
    )


def _create_legacy_analysis(
    request: AnalysisRequest,
    session_factory: sessionmaker[Session],
    *,
    owner_id: UUID,
) -> dict[str, object]:
    normalized_jurisdictions = list(dict.fromkeys(item.strip() for item in request.jurisdictions))
    if any(not item for item in normalized_jurisdictions):
        raise HTTPException(status_code=422, detail="Jurisdictions must not be blank.")
    feature = request.feature.strip()
    requirements = {
        dimension: getattr(request.requirements, dimension).strip()
        for dimension in DIMENSIONS
    }
    if not feature or any(not requirement for requirement in requirements.values()):
        raise HTTPException(
            status_code=422,
            detail="Feature and quality requirements must not be blank.",
        )
    with session_factory() as session:
        documents = session.scalars(
            select(RegulationDocument).where(
                RegulationDocument.jurisdiction.in_(normalized_jurisdictions)
            )
        ).all()
        document_ids = [document.id for document in documents]
        sections = (
            session.scalars(
                select(RegulationSection).where(
                    RegulationSection.document_id.in_(document_ids)
                )
            ).all()
            if document_ids
            else []
        )
        analysis_id = str(uuid4())
        result = build_analysis_result(
            analysis_id,
            feature,
            normalized_jurisdictions,
            requirements,
            sections,
            {document.id: document.jurisdiction for document in documents},
        )
        record = AnalysisRecord(
            id=analysis_id,
            owner_id=owner_id,
            feature=feature,
            jurisdictions_json=json.dumps(normalized_jurisdictions),
            requirements_json=json.dumps(requirements),
            result_json=json.dumps(result),
        )
        session.add(record)
        session.commit()
        return result


@router.get("/analysis/{analysis_id}", tags=["analysis"])
def get_analysis(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    phase4_result = _phase4_analysis_or_none(session, analysis_id, current_user)
    if phase4_result is not None:
        return phase4_result.model_dump(mode="json")
    _, result = _get_analysis(session, analysis_id, current_user)
    return result


@router.get("/analysis/{analysis_id}/conflicts", tags=["analysis"])
def get_analysis_conflicts(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    phase4_result = _phase4_analysis_or_none(session, analysis_id, current_user)
    if phase4_result is not None:
        return conflicts_response(phase4_result).model_dump(mode="json")
    _, result = _get_analysis(session, analysis_id, current_user)
    return {
        "analysis_id": analysis_id,
        "status": result["status"],
        "conflicts": result["conflicts"],
        "matrix": result["matrix"],
        "disclaimer": DISCLAIMER,
    }


def _phase4_analysis_or_none(
    session: Session,
    analysis_id: str,
    current_user: User,
) -> Phase4AnalysisResponse | None:
    try:
        parsed_id = UUID(analysis_id)
    except ValueError:
        return None
    try:
        analysis = session.get(Analysis, parsed_id)
        if analysis is None or (
            current_user.role != UserRole.ADMIN
            and analysis.owner_id != current_user.id
        ):
            return None
        return load_phase4_analysis(session, parsed_id)
    except (RuntimeError, SQLAlchemyError) as error:
        logger.exception("Could not load Phase 4 analysis %s", analysis_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not load the saved legal analysis.",
        ) from error


@router.get("/analysis/{analysis_id}/architecture", tags=["analysis"])
def get_analysis_architecture(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    _, result = _get_analysis(session, analysis_id, current_user)
    return {"analysis_id": analysis_id, **result["architecture"]}


@router.get("/analysis/{analysis_id}/policies", tags=["analysis"])
def get_analysis_policies(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    _, result = _get_analysis(session, analysis_id, current_user)
    return {
        "analysis_id": analysis_id,
        "policies": result["policies"],
        "disclaimer": DISCLAIMER,
    }


@router.post("/amendments/simulate", status_code=status.HTTP_201_CREATED, tags=["amendments"])
def simulate_amendment(
    request: AmendmentRequest,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    analysis, result = _get_analysis(session, request.analysis_id, current_user)
    if request.jurisdiction and request.jurisdiction.casefold() not in {
        jurisdiction.casefold() for jurisdiction in json.loads(analysis.jurisdictions_json)
    }:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The amendment jurisdiction must be included in the analysis.",
        )
    requirements = json.loads(analysis.requirements_json)
    amendment_section = RegulationSection(
        id=str(uuid4()),
        document_id="simulated-amendment",
        section_number=1,
        title="Simulated amendment",
        text=request.amendment_text,
    )
    matches = find_clause_matches(requirements, [amendment_section])
    impact = {
        "analysis_id": analysis.id,
        "matched_dimensions": sorted({match["dimension"] for match in matches}),
        "potential_impacts": matches,
        "status": "review_required" if matches else "no_keyword_overlap_found",
        "disclaimer": DISCLAIMER,
    }
    amendment = AmendmentRecord(
        id=str(uuid4()),
        analysis_id=analysis.id,
        amendment_text=request.amendment_text,
        jurisdiction=request.jurisdiction,
        impact_json=json.dumps(impact),
    )
    session.add(amendment)
    session.commit()
    return {
        "id": amendment.id,
        "analysis_id": analysis.id,
        "amendment_text": amendment.amendment_text,
        "jurisdiction": amendment.jurisdiction,
        "impact": impact,
        "created_at": _created_at(amendment.created_at),
        "analysis_status": result["status"],
    }


@router.get("/amendments/{amendment_id}", tags=["amendments"])
def get_amendment(
    amendment_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    amendment = session.get(AmendmentRecord, amendment_id)
    if amendment is None:
        raise HTTPException(status_code=404, detail="Amendment not found.")
    _get_analysis(session, amendment.analysis_id, current_user)
    return {
        "id": amendment.id,
        "analysis_id": amendment.analysis_id,
        "amendment_text": amendment.amendment_text,
        "jurisdiction": amendment.jurisdiction,
        "impact": json.loads(amendment.impact_json),
        "created_at": _created_at(amendment.created_at),
    }


@router.get("/reports/{analysis_id}", tags=["reports"])
def get_report(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    _, result = _get_analysis(session, analysis_id, current_user)
    return result


@router.get("/reports/{analysis_id}/pdf", tags=["reports"])
def get_report_pdf(
    analysis_id: str,
    session: Session = Depends(get_db_session),
    current_user: User = Depends(get_current_user),
):
    from fastapi.responses import Response

    _, result = _get_analysis(session, analysis_id, current_user)
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=letter)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("LexForge Analysis Report", styles["Title"]),
        Spacer(1, 12),
        Paragraph(f"Analysis ID: {analysis_id}", styles["BodyText"]),
        Paragraph(escape(f"Feature: {result['feature']}"), styles["BodyText"]),
        Paragraph(
            escape(f"Jurisdictions: {', '.join(result['jurisdictions'])}"),
            styles["BodyText"],
        ),
        Spacer(1, 12),
        Paragraph("Potential clause matches", styles["Heading2"]),
    ]
    for conflict in result["conflicts"]:
        story.append(
            Paragraph(
                escape(
                    f"{conflict['dimension']}: {conflict['section_title']} "
                    f"(matched terms: {', '.join(conflict['matched_terms'])})"
                ),
                styles["BodyText"],
            )
        )
        story.append(Spacer(1, 6))
    story.extend((Spacer(1, 12), Paragraph(DISCLAIMER, styles["BodyText"])))
    document.build(story)
    filename = f"lexforge-report-{analysis_id}.pdf"
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
