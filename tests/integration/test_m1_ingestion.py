"""Postgres-specific M1 guarantees: advisory locks, SKIP LOCKED and version activation."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import func, select

from app.core.config import Impl
from app.dependencies import build_components
from app.domain.types import DocumentState, DocumentUpload, JobState, SourceType, Visibility
from app.models.tables import Document, IngestionJob
from app.repositories.documents import DocumentRepository
from app.services.ingestion import IngestionService
from app.workers.ingestion_worker import process_next_job

pytestmark = pytest.mark.integration


@pytest.fixture
def real_service(database, alembic_config, settings):
    command.upgrade(alembic_config, "head")
    real = settings.model_copy(update={"ingestion_impl": Impl.REAL})
    return IngestionService(real, database)


def item(name, content=b"# Intro\nUseful knowledge"):
    return DocumentUpload(
        name, io.BytesIO(content), SourceType.COURSE_MATERIAL, Visibility.GENERAL, None, 1
    )


def test_simultaneous_duplicate_uploads_share_version_and_job(real_service, learner, database):
    name = f"concurrent-{uuid4()}.md"
    barrier = threading.Barrier(2)

    def submit(_):
        barrier.wait(timeout=10)
        return real_service.submit(item(name), learner)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.map(submit, range(2))
    assert first == second
    with database.new_session() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(Document).where(Document.id == first.document_id)
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(IngestionJob)
                .where(IngestionJob.document_id == first.document_id)
            )
            == 1
        )


def test_locked_job_is_skipped_and_finished_out_of_order(real_service, learner, database):
    # Drain any jobs left by this module's previous test.
    components = build_components(real_service.settings, database)
    while process_next_job(components, database, real_service.settings):
        pass
    name = f"version-{uuid4()}.md"
    first = real_service.submit(item(name), learner)
    second = real_service.submit(item(name, b"new text"), learner)
    repository = DocumentRepository(database)
    with database.new_session() as session, session.begin():
        locked = session.scalar(
            select(IngestionJob)
            .where(
                IngestionJob.document_id == first.document_id,
                IngestionJob.document_version == 1,
            )
            .with_for_update()
        )
        new_job, _ = repository.claim(3)
        assert new_job.document_version == 2
        assert locked.status == JobState.QUEUED
    old_job, _ = repository.claim(3)
    repository.complete(new_job.id, 1)
    repository.complete(old_job.id, 1)
    with database.new_session() as session:
        assert session.get(Document, (first.document_id, second.version)).is_active
        assert not session.get(Document, (first.document_id, first.version)).is_active


def test_real_upload_and_worker_with_remaining_stubs(real_service, learner, database):
    result = real_service.submit(item(f"worker-{uuid4()}.md"), learner)
    components = build_components(real_service.settings, database)
    for _ in range(20):
        if not process_next_job(components, database, real_service.settings):
            break
    indexed = real_service.get_status(result.document_id, learner)
    assert indexed.status is DocumentState.INDEXED
    assert indexed.chunk_count == 0  # M3's stub does not write SQL chunks.
