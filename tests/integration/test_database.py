"""Migrations and tables on a real Postgres. Uses its own database, never your local data."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import Database, get_session
from app.main import create_app
from app.models import (
    Base,
    Chunk,
    ConversationRow,
    ConversationTurnRow,
    Document,
    Embedding,
    IngestionJob,
)
from app.models.tables import EMBEDDING_DIMENSION

pytestmark = pytest.mark.integration

TABLES = {"document", "ingestion_job", "chunk", "embedding", "audit_event"} | {
    "conversation",
    "conversation_turn",
}


@pytest.fixture
def session(database: Database, alembic_config: Config) -> Iterator[Session]:
    command.upgrade(alembic_config, "head")
    with database.new_session() as session:
        yield session  # never committed


def vector(*start: float) -> list[float]:
    return [*start, *[0.0] * (EMBEDDING_DIMENSION - len(start))]


def document(version: int = 1, **changes: object) -> Document:
    values = {
        "id": "doc-1",
        "version": version,
        "source_name": "guide.md",
        "source_type": "course_material",
        "checksum": f"sha256:{version}",
        "status": "INDEXED",
        "visibility": "general",
        "object_key": "documents/1",
        "is_active": True,
        "created_by": uuid.uuid4(),
    }
    return Document(**(values | changes))


def test_there_is_one_migration_head(alembic_config: Config) -> None:
    assert len(ScriptDirectory.from_config(alembic_config).get_heads()) == 1


def test_upgrade_downgrade_upgrade(database: Database, alembic_config: Config) -> None:
    def tables() -> set[str]:
        return set(inspect(database.engine).get_table_names()) - {"alembic_version"}

    command.upgrade(alembic_config, "head")
    assert tables() == TABLES
    command.downgrade(alembic_config, "base")
    assert tables() == set()
    command.upgrade(alembic_config, "head")
    assert tables() == TABLES


def test_models_match_the_migrations(session: Session) -> None:
    """Fails when someone changes a model without a migration."""
    context = MigrationContext.configure(session.connection())
    assert compare_metadata(context, Base.metadata) == []


def test_vector_extension_exists(session: Session) -> None:
    query = text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
    assert session.scalar(query) == 1


def test_only_one_active_version(session: Session) -> None:
    session.add_all([document(1), document(2, is_active=False)])
    session.flush()
    session.add(document(3))
    with pytest.raises(IntegrityError, match="uq_document_active_version"):
        session.flush()


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"status": "DONE"}, "ck_document_status"),
        ({"visibility": "learner-private"}, "ck_document_visibility"),
        ({"visibility": "course"}, "ck_document_course_id"),
        ({"version": 0}, "ck_document_version"),
    ],
)
def test_invalid_documents(session: Session, changes: dict[str, object], constraint: str) -> None:
    session.add(document(**changes))
    with pytest.raises(IntegrityError, match=constraint):
        session.flush()


def test_vectors_can_be_stored_and_compared(session: Session) -> None:
    session.add(document())
    session.flush()
    session.add(IngestionJob(document_id="doc-1", document_version=1, status="QUEUED"))
    for ordinal, numbers in enumerate([vector(1.0, 0.0), vector(0.0, 1.0)]):
        session.add(
            Chunk(
                id=f"c{ordinal}",
                document_id="doc-1",
                document_version=1,
                ordinal=ordinal,
                token_count=1,
                content="text",
                content_hash="x",
                extra={"language": "en"},
            )
        )
        session.flush()
        session.add(Embedding(chunk_id=f"c{ordinal}", model="m", model_version="1", vector=numbers))
    session.flush()

    nearest = select(Embedding.chunk_id).order_by(
        Embedding.vector.cosine_distance(vector(0.1, 0.9))
    )
    assert list(session.scalars(nearest)) == ["c1", "c0"]
    job = session.scalars(select(IngestionJob)).one()
    assert (job.attempts, job.error_code) == (0, None)
    assert session.scalar(select(IngestionJob.next_attempt_at <= func.now()))
    assert session.scalar(text("SELECT metadata->>'language' FROM chunk LIMIT 1")) == "en"

    session.add(
        Chunk(
            id="other",
            document_id="doc-1",
            document_version=1,
            ordinal=0,
            token_count=1,
            content="text",
            content_hash="x",
        )
    )
    with pytest.raises(IntegrityError, match="uq_chunk"):
        session.flush()


def test_job_status_is_checked(session: Session) -> None:
    session.add(document())
    session.flush()
    session.add(IngestionJob(document_id="doc-1", document_version=1, status="INDEXED"))
    with pytest.raises(IntegrityError, match="ck_ingestion_job_status"):
        session.flush()


def test_conversation_turns(session: Session) -> None:
    def turn(ordinal: int) -> ConversationTurnRow:
        return ConversationTurnRow(
            conversation_id="session-1", ordinal=ordinal, question="q", answer="a"
        )

    expires = datetime.now(UTC) + timedelta(hours=1)
    session.add(ConversationRow(id="session-1", user_id=uuid.uuid4(), expires_at=expires))
    session.flush()
    session.add_all([turn(0), turn(1)])
    session.flush()
    with pytest.raises(IntegrityError, match="uq_conversation_turn"), session.begin_nested():
        session.add(turn(1))
        session.flush()
    session.execute(delete(ConversationRow))
    assert session.scalar(select(func.count()).select_from(ConversationTurnRow)) == 0


def test_migration_stops_at_vectors_of_another_size(
    database: Database, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0002")
    count = text("SELECT count(*) FROM embedding")
    try:
        with database.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO document (id, version, source_name, source_type, checksum, status,"
                    " visibility, object_key, created_by) VALUES ('old', 1, 'a', 'b', 'c',"
                    " 'INDEXED', 'general', 'd', gen_random_uuid())"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO chunk (id, document_id, document_version, ordinal, token_count,"
                    " content, content_hash) VALUES ('old', 'old', 1, 0, 1, 'a', 'b')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO embedding (chunk_id, model, model_version, vector)"
                    " VALUES ('old', 'm', '1', '[1,2,3]')"
                )
            )
        with pytest.raises(CommandError, match=r"1 rows .* 768 numbers.*Nothing was changed"):
            command.upgrade(alembic_config, "head")
        with database.engine.connect() as connection:
            assert connection.scalar(count) == 1
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0002"
    finally:
        with database.engine.begin() as connection:
            connection.execute(text("DELETE FROM document"))
        command.upgrade(alembic_config, "head")


def test_ready_and_session(settings: Settings, database_url: str) -> None:
    app = create_app(
        settings.model_copy(
            update={"database_url": type(settings.database_url)(database_url)},
        )
    )
    assert TestClient(app).get("/health/ready").status_code == 200
    sessions = get_session(app.state.database)
    assert next(sessions).scalar(text("SELECT 1")) == 1
    sessions.close()
    app.state.database.close()
