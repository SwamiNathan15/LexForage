from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models.database import Database
from app.models.entities import (
    Amendment,
    Analysis,
    AnalysisVersion,
    ArchitectureSpecification,
    Conflict,
    LegalClause,
    Obligation,
    PolicySpecification,
    Regulation,
)
from app.models.enums import (
    AmendmentType,
    ConflictStatus,
    ConflictType,
    DocumentType,
    ObligationType,
    PolicyStatus,
    Severity,
    ValidationStatus,
)


@pytest.fixture
def database(tmp_path):
    database = Database(f"sqlite:///{tmp_path / 'phase2.db'}")
    database.initialize()
    try:
        yield database
    finally:
        database.dispose()


def _legal_graph(session):
    regulation = Regulation(
        title="Example Privacy Act",
        jurisdiction="Exampleland",
        document_type=DocumentType.STATUTE,
        source_filename="privacy-act.txt",
        source_path="/laws/privacy-act.txt",
        version="1.0",
        effective_date=date(2025, 1, 1),
        content_hash="d" * 64,
    )
    analysis = Analysis(
        feature_name="Customer profiles",
        feature_description="Manage customer account data.",
        industry="Technology",
        jurisdictions=["Exampleland"],
        data_categories=["personal data"],
        storage_locations=["Exampleland"],
        transfer_locations=[],
    )
    clause = LegalClause(
        regulation=regulation,
        clause_id="12.4",
        section_number="12",
        subsection_number="4",
        exact_text="  Personal data must be encrypted.\n",
        page_number=8,
        content_hash="a" * 64,
        version=1,
    )
    obligation_a = Obligation(
        analysis=analysis,
        legal_clause=clause,
        obligation_summary="Encrypt personal data",
        exact_legal_text=clause.exact_text,
        obligated_entity="Controller",
        action_required="Encrypt stored personal data.",
        applicability_conditions=["When personal data is stored"],
        obligation_type=ObligationType.REQUIREMENT,
        validation_status=ValidationStatus.VALIDATED,
    )
    obligation_b = Obligation(
        analysis=analysis,
        legal_clause=clause,
        obligation_summary="Use approved encryption",
        exact_legal_text=clause.exact_text,
        obligated_entity="Processor",
        action_required="Use approved encryption.",
        obligation_type=ObligationType.REQUIREMENT,
    )
    conflict = Conflict(
        analysis=analysis,
        obligation_a=obligation_a,
        obligation_b=obligation_b,
        conflict_type=ConflictType.OPERATIONAL,
        explanation="The obligations may need to be reconciled.",
        technical_impact="Encryption configuration must be consistent.",
        severity=Severity.MEDIUM,
        confidence=0.75,
        conflict_status=ConflictStatus.POTENTIAL,
        evidence_references=[
            {
                "clause_id": str(uuid4()),
                "exact_text": "Personal data must be encrypted.",
                "page_number": 8,
            }
        ],
    )
    architecture = ArchitectureSpecification(
        analysis=analysis,
        specification_json={"components": [{"name": "storage", "encrypted": True}]},
        assumptions=["Encryption is available at rest."],
        unresolved_questions=["Which key-management provider is used?"],
        validation_status=ValidationStatus.NEEDS_REVIEW,
    )
    policy = PolicySpecification(
        analysis=analysis,
        policy_name="Encryption at rest",
        policy_description="Protect stored personal data.",
        applicable_jurisdiction="Exampleland",
        legal_references=["Example Privacy Act §12.4"],
        technical_enforcement="Require storage encryption.",
        policy_status=PolicyStatus.DRAFT,
    )
    amendment = Amendment(
        regulation=regulation,
        affected_section="12.4",
        old_text=clause.exact_text,
        new_text="Personal data must use approved encryption.",
        amendment_type=AmendmentType.MODIFICATION,
        effective_date=date(2026, 1, 1),
        is_simulated=True,
    )
    version = AnalysisVersion(
        analysis=analysis,
        version_number=1,
        amendment=amendment,
        change_summary="Initial analysis snapshot.",
        snapshot_json={"status": "pending", "obligation_count": 2},
    )
    session.add_all(
        [
            regulation,
            analysis,
            clause,
            obligation_a,
            obligation_b,
            conflict,
            architecture,
            policy,
            amendment,
            version,
        ]
    )
    session.flush()
    return regulation, clause, analysis, obligation_a, conflict, architecture, policy, amendment, version


def test_create_all_creates_phase2_tables(database) -> None:
    table_names = set(inspect(database.engine).get_table_names())
    assert {
        "regulations",
        "legal_clauses",
        "feature_analyses",
        "obligations",
        "conflicts",
        "architecture_specifications",
        "policy_specifications",
        "regulation_amendments",
        "analysis_versions",
        "regulation_documents",
        "regulation_sections",
        "analyses",
        "amendments",
    } <= table_names
    with database.engine.connect() as connection:
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1


def test_models_persist_relationships_and_exact_legal_text(database) -> None:
    with database.session_factory() as session:
        graph = _legal_graph(session)
        regulation, clause, analysis, _, conflict, _, _, amendment, version = graph
        revised_clause = LegalClause(
            regulation=regulation,
            clause_id=clause.clause_id,
            section_number=clause.section_number,
            subsection_number=clause.subsection_number,
            exact_text="Personal data must use approved encryption.",
            content_hash="c" * 64,
            version=2,
        )
        session.add(revised_clause)
        session.commit()

        assert clause.exact_text == "  Personal data must be encrypted.\n"
        assert revised_clause.clause_id == clause.clause_id
        assert revised_clause.version == clause.version + 1
        assert clause in regulation.legal_clauses
        assert revised_clause in regulation.legal_clauses
        assert clause.regulation is regulation
        assert regulation.amendments == [amendment]
        assert analysis.obligations[0].legal_clause is clause
        assert analysis.conflicts == [conflict]
        assert analysis.architecture_specifications
        assert analysis.policy_specifications
        assert analysis.versions == [version]
        assert version.amendment is amendment
        assert isinstance(analysis.id, type(uuid4()))


def test_sqlite_rejects_orphan_legal_clause(database) -> None:
    with database.session_factory() as session:
        session.add(
            LegalClause(
                regulation_id=uuid4(),
                clause_id="orphan",
                section_number="1",
                exact_text="Text must remain exact.",
                content_hash="b" * 64,
                version=1,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
