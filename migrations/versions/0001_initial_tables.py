"""Vector extension and the four shared tables.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _document_foreign_key(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["document_id", "document_version"],
        ["document.id", "document.version"],
        name=f"fk_{table}_document",
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "document",
        sa.Column("id", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False, autoincrement=False),
        sa.Column("source_name", sa.Text, nullable=False),
        sa.Column("source_type", sa.Text, nullable=False),
        sa.Column("checksum", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("visibility", sa.Text, nullable=False),
        sa.Column("course_id", sa.Text),
        sa.Column("object_key", sa.Text, nullable=False),
        sa.Column("is_active", sa.Boolean, server_default=sa.text("false"), nullable=False),
        sa.Column("created_by", sa.Uuid, nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", "version", name="pk_document"),
        sa.CheckConstraint("version >= 1", name=op.f("ck_document_version")),
        sa.CheckConstraint(
            "status IN ('RECEIVED', 'VALIDATING', 'QUEUED', 'PROCESSING', 'INDEXED', 'FAILED', "
            "'REINDEX_QUEUED', 'DELETED')",
            name=op.f("ck_document_status"),
        ),
        sa.CheckConstraint(
            "visibility IN ('general', 'course', 'trainer')",
            name=op.f("ck_document_visibility"),
        ),
        sa.CheckConstraint(
            "visibility <> 'course' OR course_id IS NOT NULL",
            name=op.f("ck_document_course_id"),
        ),
    )
    op.create_index(
        "uq_document_active_version",
        "document",
        ["id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index("ix_document_checksum", "document", ["checksum"])

    op.create_table(
        "ingestion_job",
        sa.Column("id", sa.Uuid, server_default=sa.func.gen_random_uuid(), nullable=False),
        sa.Column("document_id", sa.Text, nullable=False),
        sa.Column("document_version", sa.Integer, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, server_default=sa.text("0"), nullable=False),
        sa.Column("error_code", sa.Text),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_ingestion_job"),
        _document_foreign_key("ingestion_job"),
    )
    op.create_index(
        "ix_ingestion_job_document_id_document_version",
        "ingestion_job",
        ["document_id", "document_version"],
    )
    op.create_index("ix_ingestion_job_status_created_at", "ingestion_job", ["status", "created_at"])

    op.create_table(
        "chunk",
        sa.Column("id", sa.Text, nullable=False),
        sa.Column("document_id", sa.Text, nullable=False),
        sa.Column("document_version", sa.Integer, nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("page", sa.Integer),
        sa.Column("section", sa.Text),
        sa.Column("token_count", sa.Integer, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB,
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_chunk"),
        sa.UniqueConstraint(
            "document_id",
            "document_version",
            "ordinal",
            name="uq_chunk_document_id_document_version_ordinal",
        ),
        _document_foreign_key("chunk"),
    )

    op.create_table(
        "embedding",
        sa.Column("chunk_id", sa.Text, nullable=False),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("model_version", sa.Text, nullable=False),
        # No dimension until the embedding model is chosen.
        sa.Column("vector", Vector(), nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("chunk_id", "model", "model_version", name="pk_embedding"),
        sa.ForeignKeyConstraint(
            ["chunk_id"], ["chunk.id"], name="fk_embedding_chunk", ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("embedding")
    op.drop_table("chunk")
    op.drop_table("ingestion_job")
    op.drop_table("document")
    op.execute("DROP EXTENSION IF EXISTS vector")
