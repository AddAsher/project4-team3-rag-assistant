"""Offline persistence tests; Postgres locking is covered by the integration suite."""

import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.core.errors import (
    FileTooLargeError,
    NotFoundError,
    ServiceUnavailableError,
    UnsupportedFileError,
    ValidationFailedError,
)
from app.domain.types import DocumentState, DocumentUpload, JobState, SourceType, Visibility
from app.models.tables import Chunk, Document, IngestionJob
from app.repositories import documents
from app.services import ingestion
from app.services.ingestion import IngestionService, clean_filename


@pytest.fixture
def local_database(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'm1.db'}")
    # A small SQLite schema for offline behaviour, without changing shared Postgres models.
    with engine.begin() as connection:
        connection.execute(
            text("""CREATE TABLE document (
          id TEXT, version INTEGER, source_name TEXT, source_type TEXT, checksum TEXT,
          status TEXT, visibility TEXT, course_id TEXT, object_key TEXT, is_active BOOLEAN,
          created_by TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
          updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (id, version))""")
        )
        connection.execute(
            text("""CREATE TABLE ingestion_job (
          id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))), document_id TEXT,
          document_version INTEGER, status TEXT, attempts INTEGER DEFAULT 0, error_code TEXT,
          next_attempt_at DATETIME DEFAULT CURRENT_TIMESTAMP,
          created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
          updated_at DATETIME DEFAULT CURRENT_TIMESTAMP)""")
        )
        connection.execute(
            text("""CREATE TABLE chunk (
          id TEXT PRIMARY KEY, document_id TEXT, document_version INTEGER, ordinal INTEGER,
          page INTEGER, section TEXT, token_count INTEGER, content TEXT, content_hash TEXT,
          metadata TEXT DEFAULT '{}')""")
        )
    monkeypatch.setattr(ingestion, "lock_key", lambda *_: None)
    monkeypatch.setattr(ingestion, "lock_document", lambda *_: None)
    monkeypatch.setattr(documents, "lock_document", lambda *_: None)
    yield SimpleNamespace(new_session=sessionmaker(engine, expire_on_commit=False))
    engine.dispose()


@pytest.fixture
def service(settings, local_database):
    return IngestionService(settings, local_database)


def upload(content=b"hello", name="notes.txt", version=1, visibility=Visibility.GENERAL):
    return DocumentUpload(
        name, io.BytesIO(content), SourceType.COURSE_MATERIAL, visibility, None, version
    )


def test_upload_duplicate_and_versions(service, learner, local_database):
    first = service.submit(upload(), learner)
    assert first.status is DocumentState.QUEUED
    assert service.submit(upload(version=20), learner) == first
    second = service.submit(upload(b"changed", version=5), learner)
    assert second.document_id == first.document_id and second.version == 5
    third = service.submit(upload(b"changed", visibility=Visibility.TRAINER), learner)
    assert third.version == 6
    assert service.get_status(first.document_id, learner) == third
    with local_database.new_session() as session:
        assert len(session.scalars(select(IngestionJob)).all()) == 3
        row = session.get(Document, (first.document_id, 1))
        assert (service.settings.storage_dir / row.object_key).read_bytes() == b"hello"


def test_failed_duplicate_creates_new_version(service, learner, local_database):
    first = service.submit(upload(), learner)
    with local_database.new_session() as session, session.begin():
        session.get(Document, (first.document_id, 1)).status = DocumentState.FAILED
    assert service.submit(upload(), learner).version == 2


def test_reindex_atomic_and_deduplicated(service, learner, local_database):
    first = service.submit(upload(), learner)
    with pytest.raises(NotFoundError):
        service.request_reindex([first.document_id, "unknown"], learner)
    with local_database.new_session() as session, session.begin():
        row = session.get(Document, (first.document_id, 1))
        row.status, row.is_active = DocumentState.INDEXED, True
        session.scalar(select(IngestionJob)).status = JobState.DONE
    queued = service.request_reindex([first.document_id, first.document_id], learner)
    assert len(queued) == 2 and queued[0].status is DocumentState.REINDEX_QUEUED
    service.request_reindex([first.document_id], learner)
    with local_database.new_session() as session:
        assert len(session.scalars(select(IngestionJob)).all()) == 2
        assert session.get(Document, (first.document_id, 1)).is_active


def test_limits_stop_reading_early(service, learner):
    stream = io.BytesIO(b"x" * (service.settings.max_upload_mb * 1024 * 1024 + 500))
    item = upload()
    from dataclasses import replace

    with pytest.raises(FileTooLargeError):
        service.submit(replace(item, content=stream), learner)
    assert stream.tell() == service.settings.max_upload_mb * 1024 * 1024 + 1


def test_generated_storage_name_and_sanitized_display(service, learner, local_database):
    result = service.submit(upload(name="../folder\\not\x01es.txt"), learner)
    with local_database.new_session() as session:
        row = session.get(Document, (result.document_id, 1))
        assert row.source_name == "notes.txt"
        assert row.object_key == f"{result.document_id}/v1"
        assert all(c.isalnum() or c == "-" for c in result.document_id)
    assert len(clean_filename("a" * 220)) == 200
    with pytest.raises(ValidationFailedError):
        clean_filename("../")


def test_database_commit_failure_removes_file(service, learner, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    monkeypatch.setattr(Session, "commit", Mock(side_effect=OperationalError("", {}, None)))
    # session.begin commits its transaction directly; intercept the transaction commit hook.
    from sqlalchemy import event

    def fail(_):
        raise OperationalError("", {}, None)

    event.listen(service.database.new_session.kw["bind"], "commit", fail)
    with pytest.raises(ServiceUnavailableError):
        service.submit(upload(), learner)
    assert list(service.settings.storage_dir.rglob("v*")) == []


def test_status_counts_stored_chunks(service, learner, local_database):
    first = service.submit(upload(), learner)
    with local_database.new_session() as session, session.begin():
        session.add(
            Chunk(
                id="chunk",
                document_id=first.document_id,
                document_version=1,
                ordinal=0,
                page=None,
                section=None,
                token_count=1,
                content="hello",
                content_hash="hash",
            )
        )
    assert service.get_status(first.document_id, learner).chunk_count == 1
    with pytest.raises(NotFoundError):
        service.get_status("unknown", learner)


def test_repository_retries_stale_claim_and_activation(service, learner, local_database):
    first = service.submit(upload(), learner)
    repository = documents.DocumentRepository(local_database)
    job, row = repository.claim(3)
    assert job.attempts == 1 and row.status == DocumentState.PROCESSING
    assert repository.claim(3) is None
    assert repository.heartbeat(job.id, 1)
    assert not repository.heartbeat(job.id, 99)
    repository.fail(job.id, 1, "SERVICE_UNAVAILABLE", True, 3)
    assert repository.claim(3) is None
    with local_database.new_session() as session, session.begin():
        saved = session.get(IngestionJob, job.id)
        saved.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    retry, _ = repository.claim(3)
    assert retry.attempts == 2
    with local_database.new_session() as session, session.begin():
        session.get(IngestionJob, job.id).updated_at = datetime.now(UTC) - timedelta(minutes=6)
    recovered, _ = repository.claim(3)
    assert recovered.attempts == 3
    assert repository.complete(job.id, 2) == []
    assert repository.complete(job.id, 3) == []
    assert service.get_status(first.document_id, learner).status is DocumentState.INDEXED


def test_newer_activation_wins_and_old_chunks_cleanup(service, learner, local_database):
    first = service.submit(upload(), learner)
    repository = documents.DocumentRepository(local_database)
    old_job, _ = repository.claim(3)
    second = service.submit(upload(b"new"), learner)
    new_job, _ = repository.claim(3)
    assert repository.complete(new_job.id, 1) == []
    assert repository.complete(old_job.id, 1) == [(first.document_id, 1)]
    third = service.submit(upload(b"newest"), learner)
    newest_job, _ = repository.claim(3)
    assert repository.complete(newest_job.id, 1) == [(first.document_id, second.version)]
    with local_database.new_session() as session:
        assert session.get(Document, (first.document_id, third.version)).is_active
        assert not session.get(Document, (first.document_id, 1)).is_active


@pytest.mark.parametrize("name", ["image-named.pdf", "binary-named.txt", "windows-1252.txt"])
def test_invalid_fixture_never_reaches_database(service, learner, name):
    with pytest.raises(UnsupportedFileError):
        service.submit(
            upload((Path("tests/fixtures/documents") / name).read_bytes(), name), learner
        )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("prompt-injection.md", DocumentState.INDEXED),
        ("scripted.html", DocumentState.INDEXED),
        ("blank.md", DocumentState.FAILED),
        ("no-text.pdf", DocumentState.FAILED),
        ("broken.pdf", DocumentState.FAILED),
        ("password.pdf", DocumentState.FAILED),
    ],
)
def test_difficult_fixtures_through_worker(
    service, learner, local_database, monkeypatch, name, expected
):
    from app.core.config import Impl
    from app.dependencies import build_components
    from app.workers import ingestion_worker

    real = service.settings.model_copy(update={"ingestion_impl": Impl.REAL})
    components = build_components(real, local_database)
    monkeypatch.setattr(ingestion_worker, "HEARTBEAT_FILE", real.storage_dir.parent / "heartbeat")
    result = service.submit(
        upload((Path("tests/fixtures/documents") / name).read_bytes(), name), learner
    )
    assert ingestion_worker.process_next_job(components, local_database, real)
    assert service.get_status(result.document_id, learner).status is expected
    assert not ingestion_worker.process_next_job(components, local_database, real)


def test_embedding_outage_then_recovery_keeps_active_version(
    service, learner, local_database, monkeypatch
):
    from dataclasses import replace

    from app.core.config import Impl
    from app.dependencies import build_components
    from app.workers import ingestion_worker

    real = service.settings.model_copy(update={"ingestion_impl": Impl.REAL})
    components = build_components(real, local_database)
    monkeypatch.setattr(ingestion_worker, "HEARTBEAT_FILE", real.storage_dir.parent / "heartbeat")
    first = service.submit(upload(), learner)
    assert ingestion_worker.process_next_job(components, local_database, real)
    second = service.submit(upload(b"updated"), learner)
    embeddings = Mock()
    embeddings.embed_documents.side_effect = ServiceUnavailableError()
    assert ingestion_worker.process_next_job(
        replace(components, embeddings=embeddings), local_database, real
    )
    with local_database.new_session() as session, session.begin():
        assert session.get(Document, (first.document_id, 1)).is_active
        job = session.scalar(select(IngestionJob).where(IngestionJob.document_version == 2))
        assert job.status == JobState.QUEUED and job.attempts == 1
        job.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    assert ingestion_worker.process_next_job(components, local_database, real)
    with local_database.new_session() as session:
        assert session.get(Document, (first.document_id, second.version)).is_active
        assert not session.get(Document, (first.document_id, 1)).is_active


def test_exhausted_crashed_attempt_is_terminal(service, learner, local_database):
    service.submit(upload(), learner)
    repository = documents.DocumentRepository(local_database)
    job, _ = repository.claim(1)
    with local_database.new_session() as session, session.begin():
        session.get(IngestionJob, job.id).updated_at = datetime.now(UTC) - timedelta(minutes=6)
    exhausted, row = repository.claim(1)
    assert exhausted.status == JobState.FAILED
    assert exhausted.error_code == "ATTEMPTS_EXHAUSTED"
    assert exhausted.attempts == 1
    assert row.status == DocumentState.FAILED
    assert repository.claim(1) is None


def test_stale_failure_cannot_overwrite_success(service, learner, local_database):
    result = service.submit(upload(), learner)
    repository = documents.DocumentRepository(local_database)
    job, _ = repository.claim(3)
    repository.fail(job.id, 99, "PROCESSING_ERROR", False, 3)
    repository.complete(job.id, 1)
    repository.fail(job.id, 1, "PROCESSING_ERROR", False, 3)
    assert service.get_status(result.document_id, learner).status is DocumentState.INDEXED


@pytest.mark.parametrize("method", ["get_status", "request_reindex"])
def test_database_outage_becomes_service_unavailable(service, learner, monkeypatch, method):
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr(
        service.database,
        "new_session",
        Mock(side_effect=OperationalError("private database details", {}, None)),
    )
    argument = "doc-test" if method == "get_status" else ["doc-test"]
    with pytest.raises(ServiceUnavailableError) as raised:
        getattr(service, method)(argument, learner)
    assert "private database details" not in str(raised.value)


@pytest.mark.parametrize(
    ("operation", "missing_entity"),
    [
        ("claim", Document),
        ("complete", IngestionJob),
        ("complete", Document),
        ("fail", Document),
    ],
)
def test_missing_queue_records_fail_safely_and_roll_back(
    service, learner, local_database, monkeypatch, operation, missing_entity
):
    from sqlalchemy.orm import Session

    result = service.submit(upload(), learner)
    repository = documents.DocumentRepository(local_database)
    with local_database.new_session() as session:
        job_id = session.scalar(select(IngestionJob.id))
    if operation != "claim":
        repository.claim(3)
    original_get = Session.get

    def missing_record(session, entity, *args, **kwargs):
        if entity is missing_entity:
            return None
        return original_get(session, entity, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Session, "get", missing_record)
        with pytest.raises(ServiceUnavailableError) as raised:
            if operation == "claim":
                repository.claim(3)
            elif operation == "complete":
                repository.complete(job_id, 1)
            else:
                repository.fail(job_id, 1, "PROCESSING_ERROR", False, 3)
        assert str(raised.value) == ServiceUnavailableError.default_message

    with local_database.new_session() as session:
        row = session.get(Document, (result.document_id, result.version))
        job = session.get(IngestionJob, job_id)
        assert not row.is_active
        assert job.error_code is None
        if operation == "claim":
            assert row.status == DocumentState.QUEUED
            assert job.status == JobState.QUEUED and job.attempts == 0
        else:
            assert row.status == DocumentState.PROCESSING
            assert job.status == JobState.PROCESSING and job.attempts == 1
