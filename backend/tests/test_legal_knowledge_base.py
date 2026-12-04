from uuid import uuid4

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.models.enums import IngestionStatus
from app.services.document_ingestion import (
    extract_pdf_pages,
    extract_txt_pages,
    generate_clause_id,
    parse_legal_structure,
    sha256_hash,
)
from app.services.vector_store import (
    EmbeddingError,
    LegalClauseVector,
    VectorStore,
)
from tests.fakes import FakeEmbeddingModel
from tests.auth_helpers import configure_test_admin

SYNTHETIC_STATUTE = (
    "Section 5(1)\n"
    "Healthcare patient data must be stored securely in India.\n\n"
    "Article 12(2)\n"
    "Cross-border healthcare data transfers require safeguards.\n"
)


def _client(tmp_path, max_upload_size_bytes: int = 1024 * 1024):
    embedding_model = FakeEmbeddingModel()
    vector_store = VectorStore(
        persist_directory=tmp_path / "chroma",
        collection_name="synthetic_legal_test_clauses",
        embedding_model_name="synthetic-hash-model",
        embedding_backend=embedding_model,
    )
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'knowledge-base.db'}",
        chroma_persist_directory=tmp_path / "chroma",
        document_storage_path=tmp_path / "documents",
        max_upload_size_bytes=max_upload_size_bytes,
    )
    app = create_app(settings, vector_store=vector_store)
    configure_test_admin(app)
    return app, TestClient(app), vector_store, embedding_model


def _upload(
    client: TestClient,
    content: bytes,
    *,
    filename: str = "synthetic-statute.txt",
    title: str = "Synthetic Test Corpus — Data Safeguards Act",
    jurisdiction: str = "India",
    version: str = "1.0",
):
    return client.post(
        "/api/v1/regulations/ingest",
        data={
            "title": title,
            "jurisdiction": jurisdiction,
            "document_version": version,
            "effective_date": "2025-01-01",
        },
        files={"file": (filename, content, "text/plain")},
    )


def test_txt_extraction_section_parsing_clause_ids_and_hashes() -> None:
    source = (
        "Chapter I\n"
        "Section 5\nA exact text.\n"
        "Section 5(1)\nB exact text.\n"
        "Article 12(2)\nC exact text.\n"
        "5.1\nD exact text.\n"
        "5.1.2\nE exact text.\n"
    )
    pages = extract_txt_pages(source.encode("utf-8"))
    clauses = parse_legal_structure(pages)

    assert pages[0].text == source
    assert [(clause.section_number, clause.subsection_number) for clause in clauses] == [
        (None, None),
        ("Section 5", None),
        ("Section 5", "1"),
        ("Article 12", "2"),
        ("5", "1"),
        ("5", "1.2"),
    ]
    assert clauses[1].exact_text == "Section 5\nA exact text.\n"
    assert clauses[-1].exact_text == "5.1.2\nE exact text.\n"
    assert all(len(clause.id.bytes) == 16 for clause in clauses)
    assert all(clause.clause_id == str(clause.id) for clause in clauses)
    assert clauses[1].content_hash == sha256_hash(clauses[1].exact_text)
    assert len(generate_clause_id().bytes) == 16


def test_unrecognized_structure_is_unclassified_and_original_text_is_retained() -> None:
    source = "  Appendix Alpha\r\nUnclassified source text.\r\n"
    clauses = parse_legal_structure(extract_txt_pages(source.encode("utf-8")))
    assert len(clauses) == 1
    assert clauses[0].section_number is None
    assert clauses[0].subsection_number is None
    assert clauses[0].exact_text == source


def test_pdf_extraction_records_page_numbers() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Section 9\nSynthetic patient data clause.")
    content = document.tobytes()
    document.close()

    pages = extract_pdf_pages(content)
    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert "Synthetic patient data clause." in pages[0].text


def test_vector_store_embeds_indexes_deduplicates_and_retrieves_by_id(tmp_path) -> None:
    embeddings = FakeEmbeddingModel()
    store = VectorStore(
        tmp_path / "chroma",
        "synthetic_vector_store_test",
        "synthetic-hash-model",
        embedding_backend=embeddings,
    )
    clause = LegalClauseVector(
        clause_id=str(uuid4()),
        regulation_id=str(uuid4()),
        statute_name="Synthetic test statute",
        jurisdiction="India",
        section_number="Section 5",
        subsection_number="1",
        document_version="1.0",
        content_hash=sha256_hash("Synthetic patient data must be protected."),
        exact_text="Synthetic patient data must be protected.",
    )

    assert store.upsert_clauses([clause]) == 1
    assert store.upsert_clauses([clause]) == 0
    assert store.count() == 1
    assert store.contains_clause(clause.clause_id)
    assert store.get_clause_by_id(clause.clause_id).metadata["content_hash"] == clause.content_hash
    assert embeddings.calls == [[clause.exact_text], [clause.exact_text]]
    matches = store.query("patient data protection", ["India"], None, top_k=5)
    assert matches[0].clause_id == clause.clause_id


def test_embedding_failure_is_explicit(tmp_path) -> None:
    class BrokenEmbedding:
        def embed(self, _: list[str]) -> list[list[float]]:
            raise RuntimeError("test model failure")

    store = VectorStore(
        tmp_path / "chroma",
        "synthetic_failed_embedding_test",
        "synthetic-failing-model",
        embedding_backend=BrokenEmbedding(),
    )
    clause = LegalClauseVector(
        clause_id=str(uuid4()),
        regulation_id=str(uuid4()),
        statute_name="Synthetic test statute",
        jurisdiction="India",
        section_number=None,
        subsection_number=None,
        document_version="1.0",
        content_hash=sha256_hash("Synthetic text."),
        exact_text="Synthetic text.",
    )
    with pytest.raises(EmbeddingError):
        store.upsert_clauses([clause])


def test_ingestion_search_filters_exact_source_and_relevance_threshold(tmp_path) -> None:
    _, client, store, embedding_model = _client(tmp_path)
    with client:
        india = _upload(client, SYNTHETIC_STATUTE.encode("utf-8"))
        assert india.status_code == 201
        india_body = india.json()
        assert india_body["ingestion_status"] == IngestionStatus.INGESTED
        assert india_body["total_pages"] == 1
        assert india_body["total_clauses"] == 2
        assert india_body["indexed_clauses"] == 2
        assert india_body["unclassified_chunks"] == 0

        europe_text = (
            "Section 2\n"
            "Healthcare patient data storage and cross-border transfer requirements "
            "must be assessed in Europe.\n"
        )
        europe = _upload(
            client,
            europe_text.encode("utf-8"),
            title="Synthetic Test Corpus — Europe Transfers Act",
            jurisdiction="European Union",
        )
        assert europe.status_code == 201

        list_result = client.get("/api/v1/regulations").json()
        assert len(list_result["regulations"]) == 2
        assert len(list_result["documents"]) == 2

        document = client.get(f"/api/v1/regulations/{india_body['regulation_id']}")
        assert document.status_code == 200
        stored_clauses = client.get(
            f"/api/v1/regulations/{india_body['regulation_id']}/sections",
            params={"offset": 0, "limit": 1},
        ).json()
        assert stored_clauses["total"] == 2
        assert len(stored_clauses["sections"]) == 1

        query = {
            "query": "Healthcare patient data storage and cross-border transfer requirements",
            "jurisdictions": ["India", "European Union"],
            "regulation_ids": [],
            "top_k": 10,
            "minimum_relevance": 0.3,
        }
        response = client.post("/api/v1/regulations/search", json=query)
        assert response.status_code == 200
        result = response.json()
        assert result["total_results"] >= 2
        assert result["insufficient_evidence"] is False
        assert {item["jurisdiction"] for item in result["results"]} == {
            "India",
            "European Union",
        }
        assert all(item["relevance_score"] >= 0.3 for item in result["results"])
        assert all(item["exact_text"] for item in result["results"])
        assert all(len(item["content_hash"]) == 64 for item in result["results"])

        india_only = client.post(
            "/api/v1/regulations/search",
            json={**query, "jurisdictions": ["India"]},
        ).json()
        assert {item["jurisdiction"] for item in india_only["results"]} == {"India"}

        filtered = client.post(
            "/api/v1/regulations/search",
            json={
                **query,
                "jurisdictions": ["India", "European Union"],
                "regulation_ids": [europe.json()["regulation_id"]],
            },
        ).json()
        assert {item["regulation_id"] for item in filtered["results"]} == {
            europe.json()["regulation_id"]
        }

        too_strict = client.post(
            "/api/v1/regulations/search",
            json={**query, "minimum_relevance": 1.0},
        ).json()
        assert too_strict["total_results"] == 0
        assert too_strict["insufficient_evidence"] is True
        assert "does not establish" in too_strict["message"]

        missing_evidence = client.post(
            "/api/v1/regulations/search",
            json={**query, "query": "Quantum teleportation of fictional dragons"},
        ).json()
        assert missing_evidence["insufficient_evidence"] is True

        valid_clause_ids = {
            section["id"]
            for section in client.get(
                f"/api/v1/regulations/{india_body['regulation_id']}/sections"
            ).json()["sections"]
        }
        assert all(
            item["clause_id"] in valid_clause_ids
            for item in result["results"]
            if item["jurisdiction"] == "India"
        )
        assert embedding_model.calls
        assert store.count() == 3


def test_ingestion_rejects_bad_files_and_duplicate_version_conflicts(tmp_path) -> None:
    _, client, _, _ = _client(tmp_path, max_upload_size_bytes=1024)
    with client:
        corrupted_pdf = client.post(
            "/api/v1/regulations/ingest",
            data={"title": "Synthetic Corrupt PDF", "jurisdiction": "India"},
            files={"file": ("bad.pdf", b"not a pdf", "application/pdf")},
        )
        assert corrupted_pdf.status_code == 400

        empty_text = _upload(client, b"")
        assert empty_text.status_code == 400

        too_large = _upload(client, b"x" * 1025)
        assert too_large.status_code == 413

        first = _upload(client, SYNTHETIC_STATUTE.encode("utf-8"))
        assert first.status_code == 201
        duplicate = _upload(client, SYNTHETIC_STATUTE.encode("utf-8"))
        assert duplicate.status_code == 201
        assert duplicate.json()["regulation_id"] == first.json()["regulation_id"]

        conflicting = _upload(
            client,
            b"Section 1\nDifferent synthetic legal source.",
        )
        assert conflicting.status_code == 409

        second_version = _upload(
            client,
            b"Section 1\nDifferent synthetic legal source.",
            version="1.1",
        )
        assert second_version.status_code == 201
        assert second_version.json()["regulation_id"] != first.json()["regulation_id"]


def test_retrieval_rejects_invalid_filters_and_stale_vector_metadata(tmp_path) -> None:
    app, client, store, _ = _client(tmp_path)
    with client:
        ingestion = _upload(client, SYNTHETIC_STATUTE.encode("utf-8"))
        assert ingestion.status_code == 201
        query = {
            "query": "Healthcare patient data storage",
            "jurisdictions": ["India"],
        }
        assert client.post(
            "/api/v1/regulations/search",
            json={**query, "jurisdictions": ["Atlantis"]},
        ).status_code == 422
        assert client.post(
            "/api/v1/regulations/search",
            json={**query, "regulation_ids": [str(uuid4())]},
        ).status_code == 404

        regulation_id = ingestion.json()["regulation_id"]
        clause_id = client.get(
            f"/api/v1/regulations/{regulation_id}/sections"
        ).json()["sections"][0]["id"]
        vector_record = store.get_clause_by_id(clause_id)
        assert vector_record is not None
        store._collection.update(
            ids=[clause_id],
            metadatas=[{**vector_record.metadata, "content_hash": "0" * 64}],
        )
        stale = client.post("/api/v1/regulations/search", json=query).json()
        assert clause_id not in {item["clause_id"] for item in stale["results"]}

    assert app.state.vector_store is store


def test_pdf_upload_returns_source_page_and_exact_database_text(tmp_path) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Section 7\nSynthetic healthcare patient data safeguards.")
    pdf_content = document.tobytes()
    document.close()

    _, client, _, _ = _client(tmp_path)
    with client:
        uploaded = client.post(
            "/api/v1/regulations/ingest",
            data={
                "title": "Synthetic Test Corpus — PDF Evidence Act",
                "jurisdiction": "India",
                "document_version": "1.0",
                "effective_date": "2025-01-01",
            },
            files={"file": ("synthetic.pdf", pdf_content, "application/pdf")},
        )
        assert uploaded.status_code == 201
        assert uploaded.json()["total_pages"] == 1
        regulation_id = uploaded.json()["regulation_id"]
        source_clauses = client.get(
            f"/api/v1/regulations/{regulation_id}/sections"
        ).json()["sections"]

        response = client.post(
            "/api/v1/regulations/search",
            json={
                "query": "healthcare patient data safeguards",
                "jurisdictions": ["India"],
                "minimum_relevance": 0.1,
            },
        )
        assert response.status_code == 200
        item = response.json()["results"][0]
        source_clause = next(
            clause for clause in source_clauses if clause["id"] == item["clause_id"]
        )
        assert item["exact_text"] == source_clause["exact_text"]
        assert item["source_page"] == source_clause["page_number"] == 1
        assert item["content_hash"] == source_clause["content_hash"]
