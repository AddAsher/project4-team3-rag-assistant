"""Migrations and tables on a real Postgres. Uses its own database, never your local data."""

import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import Database, get_session
from app.main import create_app
from app.models import Base, Chunk, Document, Embedding, IngestionJob

pytestmark = pytest.mark.integration

TABLES = {"document", "ingestion_job", "chunk", "embedding", "audit_event"}


@pytest.fixture
def session(database: Database, alembic_config: Config) -> Iterator[Session]:
    command.upgrade(alembic_config, "head")
    with database.new_session() as session:
        yield session  # never committed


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
    for ordinal, vector in enumerate([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]):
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
        session.add(Embedding(chunk_id=f"c{ordinal}", model="m", model_version="1", vector=vector))
    session.flush()

    nearest = select(Embedding.chunk_id).order_by(Embedding.vector.cosine_distance([0.1, 0.9, 0.0]))
    assert list(session.scalars(nearest)) == ["c1", "c0"]
    job = session.scalars(select(IngestionJob)).one()
    assert (job.attempts, job.error_code) == (0, None)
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
