"""The tables that M1, M2 and M3 share. Change them only together with a migration."""

from datetime import datetime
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.types import DocumentState, Visibility


def _one_of(column: str, values: type[DocumentState] | type[Visibility]) -> str:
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
    """The worker's queue (docs/ASSUMPTIONS.md, A-08). M1 defines the status values."""

    __tablename__ = "ingestion_job"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "document_version"],
            ["document.id", "document.version"],
            ondelete="CASCADE",
        ),
        Index("ix_ingestion_job_document_id_document_version", "document_id", "document_version"),
        Index("ix_ingestion_job_status_created_at", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    document_id: Mapped[str]
    document_version: Mapped[int]
    status: Mapped[str]
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    error_code: Mapped[str | None]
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
    """No fixed dimension yet, because the model isn't chosen (docs/ASSUMPTIONS.md, A-13).

    M2 and M3 add the dimension and a vector index in a later migration.
    """

    __tablename__ = "embedding"

    chunk_id: Mapped[str] = mapped_column(
        ForeignKey("chunk.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(primary_key=True)
    model_version: Mapped[str] = mapped_column(primary_key=True)
    vector: Mapped[list[float]] = mapped_column(Vector())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
