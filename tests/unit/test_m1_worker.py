from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.config import Impl
from app.core.errors import ServiceUnavailableError, UnsupportedFileError
from app.dependencies import build_components
from app.domain.types import ExtractedSection, JobState
from app.workers import ingestion_worker as worker


@pytest.fixture
def job_setup(settings, offline_database, monkeypatch, tmp_path):
    settings = settings.model_copy(update={"ingestion_impl": Impl.REAL})
    components = build_components(settings, offline_database)
    path = settings.storage_dir / "doc-test/v1"
    path.parent.mkdir(parents=True)
    path.write_text("hello")
    job = SimpleNamespace(id=uuid4(), attempts=1, status=JobState.PROCESSING)
    row = SimpleNamespace(
        id="doc-test",
        version=1,
        object_key="doc-test/v1",
        source_name="hello.txt",
        visibility="general",
        course_id=None,
    )
    repository = Mock()
    repository.claim.return_value = (job, row)
    repository.heartbeat.return_value = True
    repository.complete.return_value = [("doc-test", 0)]
    monkeypatch.setattr(worker, "DocumentRepository", lambda _: repository)
    monkeypatch.setattr(worker, "HEARTBEAT_FILE", tmp_path / "heartbeat")
    return settings, components, repository, job, row


def test_worker_batches_embeddings_but_upserts_once(job_setup, offline_database):
    settings, components, repository, job, _row = job_setup
    chunker, embeddings, store, extractor = Mock(), Mock(), Mock(), Mock()
    chunker.chunk.return_value = [SimpleNamespace(text=f"chunk {i}") for i in range(65)]
    embeddings.embed_documents.side_effect = lambda texts: [[1.0]] * len(texts)
    extractor.extract.return_value = [ExtractedSection("body")]
    components = replace(
        components, chunker=chunker, embeddings=embeddings, vector_store=store, extractor=extractor
    )
    assert worker.process_next_job(components, offline_database, settings)
    assert [len(call.args[0]) for call in embeddings.embed_documents.call_args_list] == [32, 32, 1]
    store.upsert.assert_called_once()
    assert len(store.upsert.call_args.args[0]) == 65
    repository.complete.assert_called_once_with(job.id, 1)
    store.delete_document.assert_called_once_with("doc-test", 0)


@pytest.mark.parametrize(
    ("error", "code", "retry"),
    [
        (ServiceUnavailableError(), "SERVICE_UNAVAILABLE", True),
        (UnsupportedFileError(), "UNREADABLE_FILE", False),
        (RuntimeError("private text"), "PROCESSING_ERROR", False),
    ],
)
def test_worker_contains_failure(job_setup, offline_database, error, code, retry):
    settings, components, repository, job, _row = job_setup
    extractor = Mock()
    extractor.extract.side_effect = error
    assert worker.process_next_job(
        replace(components, extractor=extractor), offline_database, settings
    )
    repository.fail.assert_called_once_with(job.id, 1, code, retry, settings.ingestion_max_attempts)
    repository.complete.assert_not_called()


def test_no_text_fails_before_chunking(job_setup, offline_database):
    settings, components, repository, _job, _row = job_setup
    extractor = Mock()
    extractor.extract.return_value = [ExtractedSection("   ")]
    worker.process_next_job(replace(components, extractor=extractor), offline_database, settings)
    assert repository.fail.call_args.args[2] == "NO_TEXT"


def test_worker_refuses_storage_escape(job_setup, offline_database):
    settings, components, repository, _job, row = job_setup
    row.object_key = "../../outside"
    worker.process_next_job(components, offline_database, settings)
    assert repository.fail.call_args.args[2] == "UNREADABLE_FILE"


@pytest.mark.parametrize("claim", [None, RuntimeError("private database details"), "exhausted"])
def test_empty_or_unavailable_queue_does_not_stop_worker(
    job_setup, offline_database, caplog, claim
):
    settings, components, repository, job, row = job_setup
    if isinstance(claim, Exception):
        repository.claim.side_effect = claim
    elif claim == "exhausted":
        job.status = JobState.FAILED
        repository.claim.return_value = (job, row)
    else:
        repository.claim.return_value = claim
    assert worker.process_next_job(components, offline_database, settings) is (claim == "exhausted")
    repository.complete.assert_not_called()
    repository.fail.assert_not_called()
    assert "private database details" not in caplog.text


def test_lost_lease_does_not_activate(job_setup, offline_database):
    settings, components, repository, _job, _row = job_setup
    repository.heartbeat.return_value = False
    worker.process_next_job(components, offline_database, settings)
    repository.complete.assert_not_called()
    assert repository.fail.call_args.args[2:4] == ("SERVICE_UNAVAILABLE", True)


def test_empty_chunks_are_terminal(job_setup, offline_database):
    settings, components, repository, _job, _row = job_setup
    chunker = Mock()
    chunker.chunk.return_value = []
    worker.process_next_job(replace(components, chunker=chunker), offline_database, settings)
    assert repository.fail.call_args.args[2:4] == ("NO_TEXT", False)
    repository.complete.assert_not_called()


def test_missing_vectors_are_retried_without_upsert(job_setup, offline_database):
    settings, components, repository, _job, _row = job_setup
    embeddings, store = Mock(), Mock()
    embeddings.embed_documents.return_value = []
    worker.process_next_job(
        replace(components, embeddings=embeddings, vector_store=store), offline_database, settings
    )
    store.upsert.assert_not_called()
    assert repository.fail.call_args.args[2:4] == ("SERVICE_UNAVAILABLE", True)


def test_cleanup_failure_does_not_reverse_success(job_setup, offline_database, caplog):
    settings, components, repository, _job, _row = job_setup
    store = Mock()
    store.delete_document.side_effect = ServiceUnavailableError("private details")
    assert worker.process_next_job(
        replace(components, vector_store=store), offline_database, settings
    )
    repository.complete.assert_called_once()
    repository.fail.assert_not_called()
    assert "Inactive chunk cleanup deferred" in caplog.text
    assert "private details" not in caplog.text


def test_failed_job_update_is_left_for_lease_recovery(job_setup, offline_database, caplog):
    settings, components, repository, _job, _row = job_setup
    repository.heartbeat.side_effect = ServiceUnavailableError()
    repository.fail.side_effect = ServiceUnavailableError("private details")
    assert worker.process_next_job(components, offline_database, settings)
    assert "Job update deferred" in caplog.text
    assert "private details" not in caplog.text


@pytest.mark.parametrize("lose_lease", [False, True])
def test_heartbeat_runs_during_extraction(job_setup, offline_database, monkeypatch, lose_lease):
    import threading

    settings, components, repository, _job, _row = job_setup
    renewed = threading.Event()
    main_thread = threading.current_thread()

    class FastEvent(threading.Event):
        def wait(self, timeout=None):
            return super().wait(min(timeout, 0.01) if timeout is not None else None)

    lease_lost = threading.Event()
    events = iter([FastEvent(), lease_lost])
    monkeypatch.setattr(
        worker, "threading", SimpleNamespace(Event=lambda: next(events), Thread=threading.Thread)
    )

    def heartbeat(*_):
        if threading.current_thread() is not main_thread:
            renewed.set()
            if lose_lease:
                raise ServiceUnavailableError()
        return True

    def extract(*_):
        assert renewed.wait(timeout=2), "Lease was not renewed during extraction"
        if lose_lease:
            assert lease_lost.wait(timeout=2), "Heartbeat failure did not revoke the lease"
        return [ExtractedSection("body")]

    repository.heartbeat.side_effect = heartbeat
    extractor = Mock()
    extractor.extract.side_effect = extract
    worker.process_next_job(replace(components, extractor=extractor), offline_database, settings)
    if lose_lease:
        repository.complete.assert_not_called()
        assert repository.fail.call_args.args[2:4] == ("SERVICE_UNAVAILABLE", True)
    else:
        repository.complete.assert_called_once()
