"""Normalized SQLAlchemy 2.0 models for LexForge's legal domain."""

from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SQLAlchemyEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.models.database import Base
from app.models.enums import (
    AmendmentType,
    AnalysisStatus,
    ConflictStatus,
    ConflictType,
    DocumentType,
    IngestionStatus,
    ObligationType,
    PolicyStatus,
    Severity,
    UserRole,
    ValidationStatus,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator[datetime]):
    """Keep datetimes UTC-aware when SQLite returns timezone-naive values."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self,
        value: datetime | None,
        _: Dialect,
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(
        self,
        value: datetime | None,
        _: Dialect,
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def _enum_column(enum_type: type[Enum], name: str) -> SQLAlchemyEnum:
    return SQLAlchemyEnum(
        enum_type,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class Regulation(Base):
    __tablename__ = "regulations"
    __table_args__ = (
        UniqueConstraint(
            "title",
            "jurisdiction",
            "version",
            name="uq_regulation_jurisdiction_version",
        ),
        Index("ix_regulations_jurisdiction_type", "jurisdiction", "document_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    jurisdiction: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    document_type: Mapped[DocumentType] = mapped_column(
        _enum_column(DocumentType, "regulation_document_type"), nullable=False
    )
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0")
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ingestion_status: Mapped[IngestionStatus] = mapped_column(
        _enum_column(IngestionStatus, "regulation_ingestion_status"),
        nullable=False,
        default=IngestionStatus.PENDING,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    legal_clauses: Mapped[list[LegalClause]] = relationship(back_populates="regulation")
    amendments: Mapped[list[Amendment]] = relationship(back_populates="regulation")


class LegalClause(Base):
    __tablename__ = "legal_clauses"
    __table_args__ = (
        UniqueConstraint(
            "regulation_id",
            "clause_id",
            "version",
            name="uq_legal_clause_version",
        ),
        CheckConstraint("version >= 1", name="ck_legal_clause_version_positive"),
        Index("ix_legal_clauses_regulation_section", "regulation_id", "section_number"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    regulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("regulations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    clause_id: Mapped[str] = mapped_column(String(120), nullable=False)
    section_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    subsection_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    exact_text: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    regulation: Mapped[Regulation] = relationship(back_populates="legal_clauses")
    obligations: Mapped[list[Obligation]] = relationship(back_populates="legal_clause")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("ix_users_role_active", "role", "is_active"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        _enum_column(UserRole, "user_role"), nullable=False, default=UserRole.ANALYST
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now
    )

    sessions: Mapped[list[AuthSession]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("ix_auth_sessions_user_expiry", "user_id", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    user: Mapped[User] = relationship(back_populates="sessions")


class Analysis(Base):
    __tablename__ = "feature_analyses"
    __table_args__ = (Index("ix_feature_analyses_status_created", "status", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    feature_name: Mapped[str] = mapped_column(String(300), nullable=False)
    feature_description: Mapped[str] = mapped_column(Text, nullable=False)
    industry: Mapped[str] = mapped_column(String(120), nullable=False)
    jurisdictions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    data_categories: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    storage_locations: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    transfer_locations: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[AnalysisStatus] = mapped_column(
        _enum_column(AnalysisStatus, "feature_analysis_status"),
        nullable=False,
        default=AnalysisStatus.PENDING,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now
    )
    feature_analysis_json: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSON, nullable=True
    )
    citation_validation_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    citation_validation_errors: Mapped[list[dict[str, str | None]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    citation_validation_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    conflict_assessment_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    result_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    insufficient_evidence_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    obligations: Mapped[list[Obligation]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    conflicts: Mapped[list[Conflict]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    architecture_specifications: Mapped[list[ArchitectureSpecification]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    policy_specifications: Mapped[list[PolicySpecification]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    versions: Mapped[list[AnalysisVersion]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )


class Obligation(Base):
    __tablename__ = "obligations"
    __table_args__ = (Index("ix_obligations_analysis_status", "analysis_id", "validation_status"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("feature_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    clause_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("legal_clauses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    obligation_summary: Mapped[str] = mapped_column(String(2000), nullable=False)
    exact_legal_text: Mapped[str] = mapped_column(Text, nullable=False)
    obligated_entity: Mapped[str] = mapped_column(String(500), nullable=False)
    action_required: Mapped[str] = mapped_column(Text, nullable=False)
    applicability_conditions: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    obligation_type: Mapped[ObligationType] = mapped_column(
        _enum_column(ObligationType, "obligation_type"), nullable=False
    )
    validation_status: Mapped[ValidationStatus] = mapped_column(
        _enum_column(ValidationStatus, "obligation_validation_status"),
        nullable=False,
        default=ValidationStatus.PENDING,
    )
    obligation_nature: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="unclear",
        server_default=text("'unclear'"),
    )

    analysis: Mapped[Analysis] = relationship(back_populates="obligations")
    legal_clause: Mapped[LegalClause] = relationship(back_populates="obligations")
    conflicts_as_a: Mapped[list[Conflict]] = relationship(
        back_populates="obligation_a",
        foreign_keys="Conflict.obligation_a_id",
    )
    conflicts_as_b: Mapped[list[Conflict]] = relationship(
        back_populates="obligation_b",
        foreign_keys="Conflict.obligation_b_id",
    )


class Conflict(Base):
    __tablename__ = "conflicts"
    __table_args__ = (
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_conflict_confidence",
        ),
        CheckConstraint(
            "obligation_a_id != obligation_b_id",
            name="ck_conflict_distinct_obligations",
        ),
        Index("ix_conflicts_analysis_severity", "analysis_id", "severity"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("feature_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    obligation_a_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("obligations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    obligation_b_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("obligations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    conflict_type: Mapped[ConflictType] = mapped_column(
        _enum_column(ConflictType, "conflict_type"), nullable=False
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    technical_impact: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[Severity] = mapped_column(
        _enum_column(Severity, "conflict_severity"),
        nullable=False,
    )
    conflict_classification: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="unknown",
        server_default=text("'unknown'"),
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    conflict_status: Mapped[ConflictStatus] = mapped_column(
        _enum_column(ConflictStatus, "conflict_status"), nullable=False
    )
    evidence_references: Mapped[list[dict[str, str | int | None]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    conditions: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )

    analysis: Mapped[Analysis] = relationship(back_populates="conflicts")
    obligation_a: Mapped[Obligation] = relationship(
        back_populates="conflicts_as_a",
        foreign_keys=[obligation_a_id],
    )
    obligation_b: Mapped[Obligation] = relationship(
        back_populates="conflicts_as_b",
        foreign_keys=[obligation_b_id],
    )


class ArchitectureSpecification(Base):
    __tablename__ = "architecture_specifications"
    __table_args__ = (Index("ix_architecture_specs_analysis", "analysis_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("feature_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    specification_json: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    assumptions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    unresolved_questions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    validation_status: Mapped[ValidationStatus] = mapped_column(
        _enum_column(ValidationStatus, "architecture_validation_status"),
        nullable=False,
        default=ValidationStatus.PENDING,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    analysis: Mapped[Analysis] = relationship(back_populates="architecture_specifications")


class PolicySpecification(Base):
    __tablename__ = "policy_specifications"
    __table_args__ = (
        Index("ix_policy_specs_analysis_jurisdiction", "analysis_id", "applicable_jurisdiction"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("feature_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    policy_name: Mapped[str] = mapped_column(String(300), nullable=False)
    policy_description: Mapped[str] = mapped_column(Text, nullable=False)
    applicable_jurisdiction: Mapped[str] = mapped_column(String(120), nullable=False)
    legal_references: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    technical_enforcement: Mapped[str] = mapped_column(Text, nullable=False)
    policy_status: Mapped[PolicyStatus] = mapped_column(
        _enum_column(PolicyStatus, "policy_status"),
        nullable=False,
        default=PolicyStatus.DRAFT,
    )

    analysis: Mapped[Analysis] = relationship(back_populates="policy_specifications")


class Amendment(Base):
    __tablename__ = "regulation_amendments"
    __table_args__ = (
        Index(
            "ix_regulation_amendments_regulation_date",
            "regulation_id",
            "effective_date",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    regulation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("regulations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    affected_section: Mapped[str] = mapped_column(String(120), nullable=False)
    old_text: Mapped[str] = mapped_column(Text, nullable=False)
    new_text: Mapped[str] = mapped_column(Text, nullable=False)
    amendment_type: Mapped[AmendmentType] = mapped_column(
        _enum_column(AmendmentType, "amendment_type"), nullable=False
    )
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    regulation: Mapped[Regulation] = relationship(back_populates="amendments")
    analysis_versions: Mapped[list[AnalysisVersion]] = relationship(back_populates="amendment")


class AnalysisVersion(Base):
    __tablename__ = "analysis_versions"
    __table_args__ = (
        UniqueConstraint("analysis_id", "version_number", name="uq_analysis_version_number"),
        CheckConstraint("version_number >= 1", name="ck_analysis_version_positive"),
        Index("ix_analysis_versions_analysis_created", "analysis_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    analysis_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("feature_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    amendment_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("regulation_amendments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    change_summary: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_json: Mapped[dict[str, JsonValue]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utc_now
    )

    analysis: Mapped[Analysis] = relationship(back_populates="versions")
    amendment: Mapped[Amendment | None] = relationship(back_populates="analysis_versions")
