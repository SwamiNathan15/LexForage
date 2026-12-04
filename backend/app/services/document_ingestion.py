"""Statute extraction, structural parsing, SQLite persistence, and indexing."""

import hashlib
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pymupdf
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models.entities import LegalClause, Regulation
from app.models.enums import DocumentType, IngestionStatus
from app.models.workflows import RegulationDocument, RegulationSection
from app.services.vector_store import LegalClauseVector, VectorStore, VectorStoreError

logger = logging.getLogger(__name__)
_LEGAL_HEADING = re.compile(
    r"^[ \t]*(?:(?P<label>chapter|part|section|article)[ \t]+"
    r"(?P<named_number>[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*(?:\(\d+\))*)|"
    r"(?P<numeric_number>\d+(?:\.\d+)+(?:\(\d+\))*|\d+\(\d+\)))(?P<tail>[^\r\n]*)",
    re.IGNORECASE | re.MULTILINE,
)


class DocumentIngestionError(RuntimeError):
    """Base error for a document that cannot be safely ingested."""


class UnsupportedDocumentTypeError(DocumentIngestionError):
    """The uploaded file extension is not supported."""


class InvalidDocumentError(DocumentIngestionError):
    """The document is empty, corrupted, or not valid UTF-8/PDF data."""


class DocumentTooLargeError(DocumentIngestionError):
    """The uploaded document exceeds the configured byte limit."""


class DuplicateRegulationVersionError(DocumentIngestionError):
    """A regulation version already exists with different source content."""


class IngestionPersistenceError(DocumentIngestionError):
    """The regulation or clauses could not be persisted."""


class IngestionIndexingError(DocumentIngestionError):
    """SQLite persistence succeeded but vector indexing did not."""


@dataclass(frozen=True)
class PageText:
    page_number: int | None
    text: str


@dataclass(frozen=True)
class ParsedClause:
    id: UUID
    clause_id: str
    section_number: str | None
    subsection_number: str | None
    exact_text: str
    page_number: int | None
    content_hash: str


@dataclass(frozen=True)
class IngestionOutcome:
    regulation: Regulation
    total_pages: int
    total_clauses: int
    indexed_clauses: int
    unclassified_chunks: int
    warnings: list[str]
    content_type: str


def generate_clause_id() -> UUID:
    """Generate an opaque UUID; statutory numbering is stored separately."""
    return uuid4()


def sha256_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_pdf_pages(content: bytes) -> list[PageText]:
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.needs_pass:
                raise InvalidDocumentError("Password-protected PDFs are not supported.")
            pages = [
                PageText(page_number=index + 1, text=page.get_text("text", sort=False))
                for index, page in enumerate(document)
            ]
    except InvalidDocumentError:
        raise
    except (pymupdf.FileDataError, RuntimeError, ValueError) as error:
        raise InvalidDocumentError("The PDF could not be read.") from error
    if not any(page.text.strip() for page in pages):
        raise InvalidDocumentError("The PDF contains no extractable text.")
    return pages


def extract_txt_pages(content: bytes) -> list[PageText]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InvalidDocumentError("Text documents must use UTF-8 encoding.") from error
    if not text.strip():
        raise InvalidDocumentError("The text document is empty.")
    return [PageText(page_number=None, text=text)]


def _section_numbers(label: str | None, number: str) -> tuple[str | None, str | None]:
    if label is not None and label.casefold() in {"chapter", "part"}:
        return None, None
    parenthetical = re.search(r"\((\d+)\)$", number)
    if parenthetical:
        main_number = number[: parenthetical.start()]
        parenthetical_number = parenthetical.group(1)
    else:
        main_number = number
        parenthetical_number = None

    components = main_number.split(".")
    if label is not None:
        section_number = f"{label.title()} {components[0]}"
    else:
        section_number = components[0]
    subsection = ".".join(components[1:])
    if parenthetical_number is not None:
        subsection = (
            f"{subsection}({parenthetical_number})"
            if subsection
            else parenthetical_number
        )
    return section_number, subsection or None


def parse_legal_structure(pages: Sequence[PageText]) -> list[ParsedClause]:
    """Split only at recognized line-start headings; preserve each source slice."""
    clauses: list[ParsedClause] = []
    current_section: str | None = None
    current_subsection: str | None = None

    def append_chunk(
        text: str,
        page_number: int | None,
        section_number: str | None,
        subsection_number: str | None,
    ) -> None:
        if not text.strip():
            return
        clause_uuid = generate_clause_id()
        clauses.append(
            ParsedClause(
                id=clause_uuid,
                clause_id=str(clause_uuid),
                section_number=section_number,
                subsection_number=subsection_number,
                exact_text=text,
                page_number=page_number,
                content_hash=sha256_hash(text),
            )
        )

    for page in pages:
        if not page.text.strip():
            continue
        headings = list(_LEGAL_HEADING.finditer(page.text))
        if not headings:
            append_chunk(
                page.text,
                page.page_number,
                current_section,
                current_subsection,
            )
            continue

        if page.text[: headings[0].start()].strip():
            append_chunk(
                page.text[: headings[0].start()],
                page.page_number,
                current_section,
                current_subsection,
            )

        for index, heading in enumerate(headings):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(page.text)
            label = heading.group("label")
            number = heading.group("named_number") or heading.group("numeric_number")
            if number is None:
                continue
            section_number, subsection_number = _section_numbers(label, number)
            if label and label.casefold() in {"chapter", "part"}:
                current_section = None
                current_subsection = None
            elif section_number is not None:
                current_section = section_number
                current_subsection = subsection_number
            append_chunk(
                page.text[heading.start() : end],
                page.page_number,
                section_number,
                subsection_number,
            )
    return clauses


def _legacy_section_number(section_number: str | None) -> int | None:
    if section_number is None:
        return None
    match = re.search(r"\d+", section_number)
    return int(match.group()) if match else None


class DocumentIngestionService:
    """Persists source documents and exact parsed clauses before vector indexing."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        vector_store: VectorStore,
        storage_path: Path,
        max_upload_size_bytes: int,
    ) -> None:
        self._session_factory = session_factory
        self._vector_store = vector_store
        self._storage_path = storage_path
        self._max_upload_size_bytes = max_upload_size_bytes

    def ingest(
        self,
        *,
        filename: str,
        title: str,
        jurisdiction: str,
        document_version: str,
        effective_date: date | None,
        content: bytes,
    ) -> IngestionOutcome:
        safe_filename = Path(filename.replace("\\", "/")).name
        suffix = Path(safe_filename).suffix.casefold()
        if suffix not in {".pdf", ".txt"}:
            raise UnsupportedDocumentTypeError("Only PDF and TXT documents are supported.")
        if not safe_filename:
            raise InvalidDocumentError("The uploaded file must have a filename.")
        if len(content) > self._max_upload_size_bytes:
            raise DocumentTooLargeError(
                f"Documents must be at most {self._max_upload_size_bytes} bytes."
            )
        if not content:
            raise InvalidDocumentError("The uploaded document is empty.")

        if suffix == ".pdf":
            pages = extract_pdf_pages(content)
            content_type = "application/pdf"
        else:
            pages = extract_txt_pages(content)
            content_type = "text/plain"
        parsed_clauses = parse_legal_structure(pages)
        if not parsed_clauses:
            raise InvalidDocumentError("No non-empty legal text could be extracted.")

        normalized_title = title.strip() or Path(safe_filename).stem
        normalized_jurisdiction = jurisdiction.strip()
        if not normalized_jurisdiction:
            raise InvalidDocumentError("Jurisdiction must not be blank.")
        normalized_version = document_version.strip()
        if not normalized_version:
            raise InvalidDocumentError("Document version must not be blank.")
        source_hash = hashlib.sha256(content).hexdigest()

        with self._session_factory() as session:
            try:
                regulation = self._find_existing_version(
                    session,
                    normalized_title,
                    normalized_jurisdiction,
                    normalized_version,
                )
            except SQLAlchemyError as error:
                logger.exception("Could not check regulation version uniqueness")
                raise IngestionPersistenceError(
                    "Could not check whether this regulation version already exists."
                ) from error
            if regulation is not None:
                if regulation.content_hash is not None:
                    same_source = regulation.content_hash == source_hash
                else:
                    same_source = self._matches_legacy_source(
                        session, regulation, parsed_clauses, source_hash
                    )
                if not same_source:
                    raise DuplicateRegulationVersionError(
                        "This title, jurisdiction, and version already exist with different content."
                    )
            if regulation is None:
                regulation = self._persist_regulation(
                    session=session,
                    filename=safe_filename,
                    title=normalized_title,
                    jurisdiction=normalized_jurisdiction,
                    version=normalized_version,
                    effective_date=effective_date,
                    source_hash=source_hash,
                    content_type=content_type,
                    suffix=suffix,
                    content=content,
                    parsed_clauses=parsed_clauses,
                )
            else:
                try:
                    stored_clauses = session.scalars(
                        select(LegalClause).where(
                            LegalClause.regulation_id == regulation.id
                        )
                    ).all()
                except SQLAlchemyError as error:
                    logger.exception(
                        "Could not load stored clauses for regulation %s",
                        regulation.id,
                    )
                    raise IngestionPersistenceError(
                        "Could not load clauses for the existing regulation version."
                    ) from error
                parsed_clauses = [
                    ParsedClause(
                        id=clause.id,
                        clause_id=clause.clause_id,
                        section_number=clause.section_number,
                        subsection_number=clause.subsection_number,
                        exact_text=clause.exact_text,
                        page_number=clause.page_number,
                        content_hash=clause.content_hash,
                    )
                    for clause in stored_clauses
                ]

            vectors = [
                LegalClauseVector(
                    clause_id=str(clause.id),
                    regulation_id=str(regulation.id),
                    statute_name=regulation.title,
                    jurisdiction=regulation.jurisdiction,
                    section_number=clause.section_number,
                    subsection_number=clause.subsection_number,
                    document_version=regulation.version,
                    content_hash=clause.content_hash,
                    exact_text=clause.exact_text,
                )
                for clause in parsed_clauses
            ]
            try:
                self._vector_store.upsert_clauses(vectors)
            except VectorStoreError as error:
                logger.exception(
                    "Regulation %s was persisted but vector indexing failed",
                    regulation.id,
                )
                raise IngestionIndexingError(
                    "The source was saved, but vector indexing is pending; retry the same version."
                ) from error

            regulation.ingestion_status = IngestionStatus.INGESTED
            try:
                session.commit()
            except SQLAlchemyError as error:
                session.rollback()
                logger.exception("Could not save final ingestion status for %s", regulation.id)
                raise IngestionPersistenceError(
                    "The document was indexed but its ingestion status could not be saved."
                ) from error

            unclassified = sum(clause.section_number is None for clause in parsed_clauses)
            warnings = (
                [f"{unclassified} chunk(s) could not be confidently classified."]
                if unclassified
                else []
            )
            return IngestionOutcome(
                regulation=regulation,
                total_pages=len(pages),
                total_clauses=len(parsed_clauses),
                indexed_clauses=len(vectors),
                unclassified_chunks=unclassified,
                warnings=warnings,
                content_type=content_type,
            )

    @staticmethod
    def _find_existing_version(
        session: Session,
        title: str,
        jurisdiction: str,
        version: str,
    ) -> Regulation | None:
        return session.scalars(
            select(Regulation).where(
                Regulation.title == title,
                Regulation.jurisdiction == jurisdiction,
                Regulation.version == version,
            )
        ).one_or_none()

    @staticmethod
    def _matches_legacy_source(
        session: Session,
        regulation: Regulation,
        parsed_clauses: list[ParsedClause],
        source_hash: str,
    ) -> bool:
        """Compare extracted originals when a Phase 2 record has no file hash."""
        try:
            stored_clauses = session.scalars(
                select(LegalClause).where(
                    LegalClause.regulation_id == regulation.id
                )
            ).all()
        except SQLAlchemyError as error:
            logger.exception(
                "Could not compare legacy clauses for regulation %s",
                regulation.id,
            )
            raise IngestionPersistenceError(
                "Could not verify the existing regulation version."
            ) from error
        source_path = Path(regulation.source_path)
        try:
            if source_path.is_file():
                stored_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
                return stored_hash == source_hash
        except OSError:
            logger.warning(
                "Could not read legacy source file for regulation %s",
                regulation.id,
            )
        stored = [
            (
                clause.section_number,
                clause.subsection_number,
                clause.exact_text,
                clause.page_number,
            )
            for clause in stored_clauses
        ]
        incoming = [
            (
                clause.section_number,
                clause.subsection_number,
                clause.exact_text,
                clause.page_number,
            )
            for clause in parsed_clauses
        ]
        return bool(stored) and stored == incoming

    def _persist_regulation(
        self,
        *,
        session: Session,
        filename: str,
        title: str,
        jurisdiction: str,
        version: str,
        effective_date: date | None,
        source_hash: str,
        content_type: str,
        suffix: str,
        content: bytes,
        parsed_clauses: list[ParsedClause],
    ) -> Regulation:
        regulation_id = uuid4()
        self._storage_path.mkdir(parents=True, exist_ok=True)
        source_path = (self._storage_path / f"{regulation_id}{suffix}").resolve()
        try:
            source_path.write_bytes(content)
        except OSError as error:
            logger.exception("Could not store source document %s", filename)
            raise IngestionPersistenceError("The source document could not be stored.") from error

        regulation = Regulation(
            id=regulation_id,
            title=title,
            jurisdiction=jurisdiction,
            document_type=DocumentType.STATUTE,
            source_filename=filename[:255],
            source_path=str(source_path),
            version=version,
            effective_date=effective_date,
            content_hash=source_hash,
            ingestion_status=IngestionStatus.PENDING,
        )
        legal_clauses = [
            LegalClause(
                id=clause.id,
                regulation_id=regulation_id,
                clause_id=clause.clause_id,
                section_number=clause.section_number,
                subsection_number=clause.subsection_number,
                exact_text=clause.exact_text,
                page_number=clause.page_number,
                content_hash=clause.content_hash,
                version=1,
            )
            for clause in parsed_clauses
        ]
        legacy_document = RegulationDocument(
            id=str(regulation_id),
            filename=filename[:255],
            jurisdiction=jurisdiction,
            content_type=content_type,
        )
        legacy_document.sections = [
            RegulationSection(
                id=str(clause.id),
                section_number=legacy_number,
                title=clause.section_number or "Unclassified",
                text=clause.exact_text,
            )
            for clause in parsed_clauses
            if (legacy_number := _legacy_section_number(clause.section_number)) is not None
        ]
        session.add_all([regulation, *legal_clauses, legacy_document])
        try:
            session.commit()
        except IntegrityError as error:
            session.rollback()
            source_path.unlink(missing_ok=True)
            logger.exception("Regulation version already exists or violated a constraint")
            raise DuplicateRegulationVersionError(
                "The regulation version conflicts with an existing record."
            ) from error
        except SQLAlchemyError as error:
            session.rollback()
            source_path.unlink(missing_ok=True)
            logger.exception("Could not persist regulation %s", title)
            raise IngestionPersistenceError("The regulation could not be persisted.") from error
        return regulation
