"""The tables that the modules share, and M5's audit log.

Change them only together with a migration.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.types import AuditOutcome, DocumentState, JobState, Visibility

EMBEDDING_DIMENSION = 768  # nomic-embed-text


def _one_of(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(value.value) for value in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}  # noqa: RUF012


class Document(Base):
    """One row per version of a document. Only the active version may be searched."""

    __tablename__ = "document"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint(_one_of("status", DocumentState), name="status"),
        CheckConstraint(_one_of("visibility", Visibility), name="visibility"),
        CheckConstraint("visibility <> 'course' OR course_id IS NOT NULL", name="course_id"),
        Index("uq_document_active_version", "id", unique=True, postgresql_where=text("is_active")),
        Index("ix_document_checksum", "checksum"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    source_name: Mapped[str]
    source_type: Mapped[str]
    checksum: Mapped[str]
    status: Mapped[str]
    visibility: Mapped[str]
    course_id: Mapped[str | None]
    # Where the original file is stored. Never return it from the API.
    object_key: Mapped[str]
    is_active: Mapped[bool] = mapped_column(server_default=text("false"))
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class IngestionJob(Base):
    """The worker's queue (docs/ASSUMPTIONS.md, A-08)."""

    __tablename__ = "ingestion_job"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["document.id", "document.version"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_one_of("status", JobState), name="status"),
        Index("ix_ingestion_job_document_id_document_version", "document_id", "document_version"),
        Index("ix_ingestion_job_status_created_at", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    document_id: Mapped[str]
    document_version: Mapped[int]
    status: Mapped[str]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    error_code: Mapped[str | None]
    # A job is due when this time has passed. A new job is due at once.
    next_attempt_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Chunk(Base):
    __tablename__ = "chunk"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["document.id", "document.version"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("document_id", "document_version", "ordinal"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    document_id: Mapped[str]
    document_version: Mapped[int]
    ordinal: Mapped[int]
    page: Mapped[int | None]
    section: Mapped[str | None]
    token_count: Mapped[int]
    content: Mapped[str]
    content_hash: Mapped[str]
    # The column is called "metadata", but SQLAlchemy keeps that attribute name for itself.
    extra: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )


class Embedding(Base):
    """No vector index on purpose: search compares every allowed vector (A-34)."""

    __tablename__ = "embedding"

    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("chunk.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(primary_key=True)
    model_version: Mapped[str] = mapped_column(primary_key=True)
    vector: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSION))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ConversationRow(Base):
    """One chat session. After expires_at it counts as unknown (docs/ASSUMPTIONS.md, A-17)."""

    __tablename__ = "conversation"

    # The session_id of the API.
    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)


class ConversationTurnRow(Base):
    """A question and its answer. Personal: never log them."""

    __tablename__ = "conversation_turn"
    __table_args__ = (UniqueConstraint("conversation_id", "ordinal"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversation.id", ondelete="CASCADE"))
    ordinal: Mapped[int]
    question: Mapped[str]
    answer: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditEventRow(Base):
    """Only app/core/audit.py writes here, and it only inserts."""

    __tablename__ = "audit_event"
    __table_args__ = (CheckConstraint(_one_of("outcome", AuditOutcome), name="outcome"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    actor_id: Mapped[UUID] = mapped_column(index=True)
    actor_roles: Mapped[list[str]] = mapped_column(ARRAY(Text))
    action: Mapped[str]
    resource_type: Mapped[str]
    resource_id: Mapped[str | None]
    outcome: Mapped[str]
    error_code: Mapped[str | None]
    # The X-Request-Id of the request, also found in the logs.
    correlation_id: Mapped[str | None]
