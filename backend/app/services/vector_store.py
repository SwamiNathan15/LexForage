"""Persistent ChromaDB indexing backed by Sentence Transformer embeddings."""

import logging
import math
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypedDict, cast

import chromadb
from chromadb.errors import ChromaError

logger = logging.getLogger(__name__)


class VectorStoreError(RuntimeError):
    """A ChromaDB operation could not be completed."""


class EmbeddingError(VectorStoreError):
    """The configured embedding model could not produce valid vectors."""


class VectorMetadata(TypedDict):
    clause_id: str
    regulation_id: str
    statute_name: str
    jurisdiction: str
    section_number: str
    subsection_number: str
    document_version: str
    content_hash: str


@dataclass(frozen=True)
class LegalClauseVector:
    clause_id: str
    regulation_id: str
    statute_name: str
    jurisdiction: str
    section_number: str | None
    subsection_number: str | None
    document_version: str
    content_hash: str
    exact_text: str


@dataclass(frozen=True)
class VectorMatch:
    clause_id: str
    distance: float
    metadata: VectorMetadata


class EmbeddingBackend(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one numeric vector per input text."""


class SentenceTransformerEmbeddings:
    """Load the configured model lazily so app startup does not download weights."""

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._model = None
        self._lock = threading.Lock()

    def embed(self, texts: list[str]) -> list[list[float]]:
        from sentence_transformers import SentenceTransformer

        with self._lock:
            if self._model is None:
                self._model = SentenceTransformer(self._model_name)
            encoded = self._model.encode(
                texts,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
        return [
            [float(component) for component in vector]
            for vector in encoded.tolist()
        ]


def _read_metadata(value: object) -> VectorMetadata | None:
    if not isinstance(value, Mapping):
        return None
    expected_fields = (
        "clause_id",
        "regulation_id",
        "statute_name",
        "jurisdiction",
        "section_number",
        "subsection_number",
        "document_version",
        "content_hash",
    )
    fields = {key: value.get(key) for key in expected_fields}
    if any(not isinstance(item, str) for item in fields.values()):
        return None
    return cast(VectorMetadata, fields)


class VectorStore:
    """Owns the persistent vector collection and its embedding backend."""

    def __init__(
        self,
        persist_directory: Path,
        collection_name: str,
        embedding_model_name: str,
        embedding_backend: EmbeddingBackend | None = None,
    ) -> None:
        self.embedding_model_name = embedding_model_name
        self._embedding_backend = embedding_backend
        self._embedding_lock = threading.Lock()
        try:
            self._client = chromadb.PersistentClient(path=str(persist_directory))
            self._collection = self._client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("Could not initialize the legal clause vector collection")
            raise VectorStoreError("Could not initialize the vector collection.") from error

    def is_available(self) -> bool:
        try:
            self._collection.count()
        except (ChromaError, OSError, ValueError):
            logger.exception("ChromaDB availability check failed")
            return False
        return True

    def count(self) -> int:
        try:
            return self._collection.count()
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("Could not count legal clause vectors")
            raise VectorStoreError("Could not count vector records.") from error

    def _embed(self, texts: list[str]) -> list[list[float]]:
        with self._embedding_lock:
            if self._embedding_backend is None:
                self._embedding_backend = SentenceTransformerEmbeddings(
                    self.embedding_model_name
                )
            embedding_backend = self._embedding_backend
        try:
            vectors = embedding_backend.embed(texts)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            logger.exception("Sentence Transformer embedding failed")
            raise EmbeddingError("The configured embedding model failed.") from error
        if len(vectors) != len(texts) or not vectors:
            raise EmbeddingError("The embedding model returned an invalid vector count.")
        dimensions = len(vectors[0])
        if dimensions == 0 or any(
            len(vector) != dimensions
            or any(not math.isfinite(component) for component in vector)
            for vector in vectors
        ):
            raise EmbeddingError("The embedding model returned invalid vector values.")
        return vectors

    @staticmethod
    def _metadata(clause: LegalClauseVector) -> VectorMetadata:
        return {
            "clause_id": clause.clause_id,
            "regulation_id": clause.regulation_id,
            "statute_name": clause.statute_name,
            "jurisdiction": clause.jurisdiction,
            "section_number": clause.section_number or "",
            "subsection_number": clause.subsection_number or "",
            "document_version": clause.document_version,
            "content_hash": clause.content_hash,
        }

    def upsert_clauses(self, clauses: Sequence[LegalClauseVector]) -> int:
        """Index exact source clauses, using clause UUIDs for idempotent upserts."""
        if not clauses:
            return 0
        vectors = self._embed([clause.exact_text for clause in clauses])
        ids = [clause.clause_id for clause in clauses]
        try:
            existing_result = cast(
                dict[str, object],
                self._collection.get(ids=ids, include=["metadatas"]),
            )
            existing_ids = {
                item
                for item in existing_result.get("ids", [])
                if isinstance(item, str)
            }
            self._collection.upsert(
                ids=ids,
                embeddings=vectors,
                documents=[clause.exact_text for clause in clauses],
                metadatas=[self._metadata(clause) for clause in clauses],
            )
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("Could not index legal clause records")
            raise VectorStoreError("Could not index legal clauses.") from error
        return sum(clause_id not in existing_ids for clause_id in ids)

    def get_clause_by_id(self, clause_id: str) -> VectorMatch | None:
        """Fetch vector metadata for an ID; source text must still come from SQLite."""
        try:
            result = cast(
                dict[str, object],
                self._collection.get(ids=[clause_id], include=["metadatas"]),
            )
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("Could not read vector metadata for clause %s", clause_id)
            raise VectorStoreError("Could not read the vector record.") from error
        ids = result.get("ids")
        metadata_rows = result.get("metadatas")
        if not isinstance(ids, list) or not ids or not isinstance(ids[0], str):
            return None
        if not isinstance(metadata_rows, list) or not metadata_rows:
            return None
        metadata = _read_metadata(metadata_rows[0])
        if metadata is None:
            return None
        return VectorMatch(clause_id=ids[0], distance=0.0, metadata=metadata)

    def contains_clause(self, clause_id: str) -> bool:
        return self.get_clause_by_id(clause_id) is not None

    def query(
        self,
        query_text: str,
        jurisdictions: Sequence[str],
        regulation_ids: Sequence[str] | None,
        top_k: int,
    ) -> list[VectorMatch]:
        """Query by semantic similarity with metadata filters applied in Chroma."""
        try:
            collection_size = self._collection.count()
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("Could not count legal clause vectors")
            raise VectorStoreError("Could not query the vector collection.") from error
        if collection_size == 0:
            return []
        filters: list[dict[str, object]] = []
        if jurisdictions:
            filters.append({"jurisdiction": {"$in": list(jurisdictions)}})
        if regulation_ids:
            filters.append({"regulation_id": {"$in": list(regulation_ids)}})
        where: dict[str, object] | None = None
        if len(filters) == 1:
            where = filters[0]
        elif filters:
            where = {"$and": filters}

        query_embedding = self._embed([query_text])[0]
        try:
            result = cast(
                dict[str, object],
                self._collection.query(
                    query_embeddings=[query_embedding],
                    n_results=min(max(top_k * 3, top_k), collection_size),
                    where=where,
                    include=["metadatas", "distances"],
                ),
            )
        except (ChromaError, OSError, ValueError) as error:
            logger.exception("ChromaDB legal clause query failed")
            raise VectorStoreError("The legal clause search failed.") from error

        ids_by_query = result.get("ids")
        metadata_by_query = result.get("metadatas")
        distances_by_query = result.get("distances")
        if not isinstance(ids_by_query, list) or not ids_by_query:
            return []
        ids = ids_by_query[0]
        metadata_rows = (
            metadata_by_query[0]
            if isinstance(metadata_by_query, list) and metadata_by_query
            else []
        )
        distances = (
            distances_by_query[0]
            if isinstance(distances_by_query, list) and distances_by_query
            else []
        )
        if not isinstance(ids, list):
            return []

        matches: list[VectorMatch] = []
        seen_ids: set[str] = set()
        for index, clause_id in enumerate(ids):
            if not isinstance(clause_id, str) or clause_id in seen_ids:
                continue
            if not isinstance(metadata_rows, list) or index >= len(metadata_rows):
                continue
            if not isinstance(distances, list) or index >= len(distances):
                continue
            metadata = _read_metadata(metadata_rows[index])
            distance = distances[index]
            if metadata is None or not isinstance(distance, (int, float)):
                continue
            seen_ids.add(clause_id)
            matches.append(
                VectorMatch(
                    clause_id=clause_id,
                    distance=float(distance),
                    metadata=metadata,
                )
            )
        return matches
