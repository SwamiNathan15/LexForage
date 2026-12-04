import sqlite3
from uuid import uuid4

from sqlalchemy import inspect, text

from app.models.database import Database


def test_initialize_migrates_phase2_sqlite_schema_without_losing_rows(tmp_path) -> None:
    database_path = tmp_path / "phase2-legacy.db"
    regulation_id = uuid4().hex
    clause_id = uuid4().hex
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE regulations (
                id CHAR(32) PRIMARY KEY NOT NULL,
                title VARCHAR(500) NOT NULL,
                jurisdiction VARCHAR(120) NOT NULL,
                document_type VARCHAR(10) NOT NULL,
                source_filename VARCHAR(255) NOT NULL,
                source_path VARCHAR(2048) NOT NULL,
                version INTEGER NOT NULL,
                effective_date DATE,
                ingestion_status VARCHAR(8) NOT NULL,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE legal_clauses (
                id CHAR(32) PRIMARY KEY NOT NULL,
                regulation_id CHAR(32) NOT NULL REFERENCES regulations(id),
                clause_id VARCHAR(120) NOT NULL,
                section_number VARCHAR(120) NOT NULL,
                subsection_number VARCHAR(120),
                exact_text TEXT NOT NULL,
                page_number INTEGER,
                content_hash VARCHAR(128) NOT NULL,
                version INTEGER NOT NULL
            );
            """
        )
        connection.execute(
            """
            INSERT INTO regulations
            (id, title, jurisdiction, document_type, source_filename,
             source_path, version, effective_date, ingestion_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                regulation_id,
                "Synthetic legacy statute",
                "Testland",
                "statute",
                "legacy.txt",
                "/missing/legacy.txt",
                1,
                None,
                "ingested",
                "2025-01-01 00:00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO legal_clauses
            (id, regulation_id, clause_id, section_number, subsection_number,
             exact_text, page_number, content_hash, version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clause_id,
                regulation_id,
                clause_id,
                "Section 5",
                None,
                "Section 5\nSynthetic exact legal text.\n",
                1,
                "a" * 64,
                1,
            ),
        )

    database = Database(f"sqlite:///{database_path}")
    try:
        database.initialize()
        with database.engine.connect() as connection:
            regulation_columns = {
                column["name"]: column
                for column in inspect(connection).get_columns("regulations")
            }
            clause_columns = {
                column["name"]: column
                for column in inspect(connection).get_columns("legal_clauses")
            }
            regulation = connection.execute(
                text("SELECT id, version, content_hash FROM regulations")
            ).one()
            clause = connection.execute(
                text(
                    "SELECT id, regulation_id, section_number, exact_text "
                    "FROM legal_clauses"
                )
            ).one()
            assert regulation_columns["version"]["type"].__class__.__name__ == "VARCHAR"
            assert regulation_columns["content_hash"]["nullable"] is True
            assert clause_columns["section_number"]["nullable"] is True
            assert regulation[:2] == (regulation_id, "1")
            assert regulation[2] is None
            assert clause == (
                clause_id,
                regulation_id,
                "Section 5",
                "Section 5\nSynthetic exact legal text.\n",
            )
            assert connection.exec_driver_sql(
                "PRAGMA foreign_key_check"
            ).all() == []
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1

            connection.exec_driver_sql(
                "INSERT INTO legal_clauses "
                "(id, regulation_id, clause_id, section_number, subsection_number, "
                "exact_text, page_number, content_hash, version) "
                "VALUES (?, ?, ?, NULL, NULL, ?, NULL, ?, 1)",
                (
                    uuid4().hex,
                    regulation_id,
                    str(uuid4()),
                    "Unclassified exact text.",
                    "b" * 64,
                ),
            )
    finally:
        database.dispose()


def test_initialize_adds_phase4_columns_to_existing_analysis_tables(tmp_path) -> None:
    database_path = tmp_path / "phase3-existing.db"
    analysis_id = uuid4().hex
    with sqlite3.connect(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE feature_analyses (
                id CHAR(32) PRIMARY KEY NOT NULL,
                feature_name VARCHAR(300) NOT NULL,
                feature_description TEXT NOT NULL,
                industry VARCHAR(120) NOT NULL,
                jurisdictions JSON NOT NULL,
                data_categories JSON NOT NULL,
                storage_locations JSON NOT NULL,
                transfer_locations JSON NOT NULL,
                status VARCHAR(10) NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE obligations (
                id CHAR(32) PRIMARY KEY NOT NULL
            );
            CREATE TABLE conflicts (
                id CHAR(32) PRIMARY KEY NOT NULL
            );
            CREATE TABLE analyses (
                id VARCHAR(36) PRIMARY KEY NOT NULL,
                feature TEXT NOT NULL,
                jurisdictions_json TEXT NOT NULL,
                requirements_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at DATETIME
            );
            """
        )
        connection.execute(
            """
            INSERT INTO feature_analyses
            (id, feature_name, feature_description, industry, jurisdictions,
             data_categories, storage_locations, transfer_locations, status,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                "Existing feature",
                "Existing analysis description.",
                "Unknown",
                '["Testland"]',
                "[]",
                "[]",
                "[]",
                "pending",
                "2025-01-01 00:00:00",
                "2025-01-01 00:00:00",
            ),
        )
        connection.execute(
            """
            INSERT INTO analyses
            (id, feature, jurisdictions_json, requirements_json, result_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                "Existing legacy feature",
                '["Testland"]',
                "{}",
                '{"status":"completed"}',
            ),
        )

    database = Database(f"sqlite:///{database_path}")
    try:
        database.initialize()
        with database.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT feature_name, result_status, citation_validation_status, "
                    "citation_validation_errors, citation_validation_count, "
                    "insufficient_evidence_reason, owner_id "
                    "FROM feature_analyses WHERE id = :analysis_id"
                ),
                {"analysis_id": analysis_id},
            ).one()
            obligation_columns = {
                column["name"]
                for column in inspect(connection).get_columns("obligations")
            }
            conflict_columns = {
                column["name"]
                for column in inspect(connection).get_columns("conflicts")
            }
            legacy_owner = connection.execute(
                text("SELECT owner_id FROM analyses")
            ).scalar_one()
            normalized_owner_fk = inspect(connection).get_foreign_keys(
                "feature_analyses"
            )
            legacy_owner_fk = inspect(connection).get_foreign_keys("analyses")
            assert row[0] == "Existing feature"
            assert row[1:3] == ("pending", "pending")
            assert row[3] == "[]"
            assert row[4] == 0
            assert row[5] is None
            assert row[6] is None
            assert legacy_owner is None
            assert any(
                fk["constrained_columns"] == ["owner_id"]
                and fk["referred_table"] == "users"
                for fk in normalized_owner_fk
            )
            assert any(
                fk["constrained_columns"] == ["owner_id"]
                and fk["referred_table"] == "users"
                for fk in legacy_owner_fk
            )
            assert "obligation_nature" in obligation_columns
            assert {"conflict_classification", "conditions"} <= conflict_columns
    finally:
        database.dispose()
