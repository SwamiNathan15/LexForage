"""SQLAlchemy engine and declarative base."""

import logging
import sqlite3
from pathlib import Path

from sqlalchemy import MetaData, create_engine, event, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class for persistent application models."""


class Database:
    """Owns the SQLAlchemy engine and session factory."""

    def __init__(self, database_url: str) -> None:
        url = make_url(database_url)
        if url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
            Path(url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

        connect_args = {"check_same_thread": False} if url.get_backend_name() == "sqlite" else {}
        self.engine: Engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
        if url.get_backend_name() == "sqlite":
            event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

    def initialize(self) -> None:
        """Upgrade known SQLite tables without dropping data, then create missing tables."""
        if self.engine.dialect.name == "sqlite":
            self._migrate_sqlite_phase2_schema()
        Base.metadata.create_all(bind=self.engine)
        if self.engine.dialect.name == "sqlite":
            with self.engine.connect() as connection:
                tables = set(inspect(connection).get_table_names())
                self._add_sqlite_phase4_columns(connection, tables)

    def _migrate_sqlite_phase2_schema(self) -> None:
        """Preserve existing records while aligning early domain tables with Phase 3."""
        from app.models.entities import LegalClause, Regulation

        migrations: list[type[Regulation] | type[LegalClause]] = []
        with self.engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            if "regulations" in tables:
                columns = {
                    column["name"]: column
                    for column in inspect(connection).get_columns("regulations")
                }
                version_type = str(columns.get("version", {}).get("type", "")).upper()
                if (
                    not version_type.startswith(("VARCHAR", "TEXT"))
                    or "content_hash" not in columns
                ):
                    migrations.append(Regulation)
            if "legal_clauses" in tables:
                columns = {
                    column["name"]: column
                    for column in inspect(connection).get_columns("legal_clauses")
                }
                if (
                    "section_number" in columns
                    and not columns["section_number"]["nullable"]
                ):
                    migrations.append(LegalClause)
            if migrations:
                connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
                connection.commit()
                try:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                    for model in migrations:
                        self._rebuild_sqlite_table(connection, model)
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                    connection.commit()

                violations = connection.exec_driver_sql(
                    "PRAGMA foreign_key_check"
                ).all()
                if violations:
                    raise RuntimeError(
                        "SQLite schema migration found foreign-key violations."
                    )

    @staticmethod
    def _add_sqlite_phase4_columns(connection, tables: set[str]) -> None:
        """Add structured analysis fields to pre-existing normalized tables."""
        columns_by_table = {
            "feature_analyses": {
                "owner_id": "CHAR(32) REFERENCES users(id)",
                "feature_analysis_json": "JSON",
                "citation_validation_status": (
                    "VARCHAR(20) NOT NULL DEFAULT 'pending'"
                ),
                "citation_validation_errors": (
                    "JSON NOT NULL DEFAULT '[]'"
                ),
                "citation_validation_count": "INTEGER NOT NULL DEFAULT 0",
                "conflict_assessment_status": (
                    "VARCHAR(40) NOT NULL DEFAULT 'pending'"
                ),
                "result_status": "VARCHAR(40) NOT NULL DEFAULT 'pending'",
                "insufficient_evidence_reason": "TEXT",
            },
            "obligations": {
                "obligation_nature": "VARCHAR(20) NOT NULL DEFAULT 'unclear'",
            },
            "conflicts": {
                "conflict_classification": (
                    "VARCHAR(20) NOT NULL DEFAULT 'unknown'"
                ),
                "conditions": "JSON NOT NULL DEFAULT '[]'",
            },
            "analyses": {
                "owner_id": "CHAR(32) REFERENCES users(id)",
            },
        }
        for table_name, definitions in columns_by_table.items():
            if table_name not in tables:
                continue
            existing_columns = {
                column["name"]
                for column in inspect(connection).get_columns(table_name)
            }
            for column_name, definition in definitions.items():
                if column_name not in existing_columns:
                    connection.exec_driver_sql(
                        f"ALTER TABLE {table_name} "
                        f"ADD COLUMN {column_name} {definition}"
                    )
        if "feature_analyses" in tables:
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_feature_analyses_owner_id "
                "ON feature_analyses(owner_id)"
            )
        if "analyses" in tables:
            connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_analyses_owner_id "
                "ON analyses(owner_id)"
            )
        connection.commit()

    @staticmethod
    def _rebuild_sqlite_table(
        connection,
        model: type[DeclarativeBase],
    ) -> None:
        table = model.__table__
        temporary_name = f"_lexforge_phase3_{table.name}"
        migration_metadata = MetaData()
        for existing_table in Base.metadata.sorted_tables:
            existing_table.to_metadata(migration_metadata)
        temporary_table = table.to_metadata(
            migration_metadata,
            name=temporary_name,
        )
        preparer = connection.dialect.identifier_preparer
        original_name = preparer.quote(table.name)
        temporary_name_quoted = preparer.quote(temporary_name)

        columns = {
            column["name"]
            for column in inspect(connection).get_columns(table.name)
        }
        target_columns = []
        source_expressions = []
        for column in temporary_table.columns:
            if column.name in columns:
                target_columns.append(preparer.quote(column.name))
                if column.name == "version" and table.name == "regulations":
                    source_expressions.append(
                        f"CAST({preparer.quote(column.name)} AS TEXT)"
                    )
                else:
                    source_expressions.append(preparer.quote(column.name))
            elif column.name == "content_hash" and table.name == "regulations":
                target_columns.append(preparer.quote(column.name))
                source_expressions.append("NULL")
            elif not column.nullable and column.default is None:
                raise RuntimeError(
                    f"Cannot preserve existing {table.name} rows: "
                    f"required column {column.name!r} is missing."
                )

        connection.execute(CreateTable(temporary_table))
        if columns:
            connection.exec_driver_sql(
                f"INSERT INTO {temporary_name_quoted} "
                f"({', '.join(target_columns)}) "
                f"SELECT {', '.join(source_expressions)} FROM {original_name}"
            )
        connection.exec_driver_sql(f"DROP TABLE {original_name}")
        for index in temporary_table.indexes:
            connection.execute(CreateIndex(index))
        connection.exec_driver_sql(
            f"ALTER TABLE {temporary_name_quoted} "
            f"RENAME TO {original_name}"
        )

    def is_available(self) -> bool:
        """Check database connectivity without exposing connection details."""
        try:
            with self.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            logger.exception("Database health check failed")
            return False
        return True

    def dispose(self) -> None:
        """Release pooled database connections."""
        self.engine.dispose()


def _enable_sqlite_foreign_keys(
    dbapi_connection: sqlite3.Connection,
    _: object,
) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
