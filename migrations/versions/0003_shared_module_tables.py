"""Fixed vector size, job queue columns and conversations.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError
from pgvector.sqlalchemy import Vector

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIMENSION = 768


def _timestamp(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _stop_if_vectors_do_not_fit() -> None:
    count = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM embedding WHERE vector_dims(vector) <> :dimension"),
        {"dimension": DIMENSION},
    )
    if count:
        raise CommandError(
            f"{count} rows in the table embedding hold vectors that don't have {DIMENSION} "
            "numbers, so they come from another embedding model. Nothing was changed or deleted. "
            "Remove these rows yourself, run the migration again, and then index their documents "
            "again."
        )


def upgrade() -> None:
    _stop_if_vectors_do_not_fit()
    # No vector index on purpose (docs/ASSUMPTIONS.md, A-34).
    op.alter_column("embedding", "vector", type_=Vector(DIMENSION), existing_nullable=False)

    op.add_column("ingestion_job", _timestamp("next_attempt_at"))
    op.create_check_constraint(
        op.f("ck_ingestion_job_status"),
        "ingestion_job",
        "status IN ('QUEUED', 'PROCESSING', 'DONE', 'FAILED')",
    )

    op.create_table(
        "conversation",
        sa.Column("id", sa.Text, nullable=False),
        sa.Column("user_id", sa.Uuid, nullable=False),
        _timestamp("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_conversation"),
    )
    op.create_index("ix_conversation_user_id", "conversation", ["user_id"])
    op.create_index("ix_conversation_expires_at", "conversation", ["expires_at"])

    op.create_table(
        "conversation_turn",
        sa.Column("id", sa.Uuid, server_default=sa.func.gen_random_uuid(), nullable=False),
        sa.Column("conversation_id", sa.Text, nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("answer", sa.Text, nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_conversation_turn"),
        sa.UniqueConstraint(
            "conversation_id", "ordinal", name="uq_conversation_turn_conversation_id_ordinal"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversation.id"],
            name="fk_conversation_turn_conversation",
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("conversation_turn")
    op.drop_table("conversation")
    op.drop_constraint(op.f("ck_ingestion_job_status"), "ingestion_job", type_="check")
    op.drop_column("ingestion_job", "next_attempt_at")
    op.alter_column("embedding", "vector", type_=Vector(), existing_nullable=False)
