"""Background worker with short queue transactions and a renewable processing lease."""

import logging
import signal
import tempfile
import threading
from pathlib import Path

from app.core.config import Impl, Settings, load_settings
from app.core.database import Database
from app.core.errors import ServiceUnavailableError, UnsupportedFileError
from app.core.logging import configure_logging
from app.dependencies import Components, build_components
from app.domain.types import DocumentRef, JobState, Visibility
from app.models.tables import IngestionJob
from app.repositories.documents import DocumentRepository
from app.services.extraction import detect_format

POLL_SECONDS = 1.0
# Kubernetes restarts the worker when this file is older than two minutes
# (deploy/helm/rag-assistant/templates/worker.yaml).
HEARTBEAT_FILE = Path(tempfile.gettempdir()) / "worker-heartbeat"

logger = logging.getLogger(__name__)


def beat() -> None:
    """Shows that the worker isn't stuck. M1: also call this between the steps of a long job."""
    HEARTBEAT_FILE.touch()


def process_next_job(components: Components, database: Database, settings: Settings) -> bool:
    """Process one job that is due. False when there is none, and then the worker waits a moment.

    The evaluation (M6) calls this too, so it must not depend on the loop below.
    """
    if settings.ingestion_impl is Impl.STUB:
        return False
    repository = DocumentRepository(database)
    try:
        claimed = repository.claim(settings.ingestion_max_attempts)
    except Exception:
        logger.warning("Queue unavailable", extra={"error_code": "QUEUE_UNAVAILABLE"})
        return False
    if claimed is None:
        return False
    job, row = claimed
    if job.status == JobState.FAILED:
        return True
    stopped, lost = threading.Event(), threading.Event()

    def renew() -> None:
        beat()
        if not repository.heartbeat(job.id, job.attempts):
            lost.set()
            raise ServiceUnavailableError()
        if lost.is_set():
            raise ServiceUnavailableError()

    def keep_alive() -> None:
        # This independent session also renews during slow external calls and PDF parsing.
        while not stopped.wait(15):
            try:
                renew()
            except Exception:
                lost.set()
                return

    thread = threading.Thread(target=keep_alive, daemon=True)
    thread.start()
    try:
        renew()
        root = settings.storage_dir.resolve()
        path = (root / row.object_key).resolve()
        if not path.is_relative_to(root):
            raise UnsupportedFileError()
        content = path.read_bytes()
        source_format = detect_format(content, row.source_name)
        sections = components.extractor.extract(content, source_format)
        renew()
        if not any(section.text.strip() for section in sections):
            _fail(repository, job, "NO_TEXT", False, settings)
            return True
        document = DocumentRef(
            row.id, row.version, row.source_name, Visibility(row.visibility), row.course_id
        )
        chunks = components.chunker.chunk(document, sections)
        renew()
        if not chunks:
            _fail(repository, job, "NO_TEXT", False, settings)
            return True
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), 32):
            batch = chunks[start : start + 32]
            embedded = components.embeddings.embed_documents([chunk.text for chunk in batch])
            if len(embedded) != len(batch):
                raise ServiceUnavailableError()
            vectors.extend(embedded)
            renew()
        components.vector_store.upsert(
            chunks, vectors, components.embeddings.model, components.embeddings.model_version
        )
        renew()
        obsolete = repository.complete(job.id, job.attempts)
        for document_id, version in obsolete:
            try:
                components.vector_store.delete_document(document_id, version)
            except Exception:
                # Activation is already committed. Inactive chunks cannot be searched.
                logger.warning(
                    "Inactive chunk cleanup deferred", extra={"error_code": "CLEANUP_FAILED"}
                )
        beat()
    except ServiceUnavailableError:
        _fail(repository, job, "SERVICE_UNAVAILABLE", True, settings)
    except (UnsupportedFileError, OSError):
        _fail(repository, job, "UNREADABLE_FILE", False, settings)
    except Exception:
        _fail(repository, job, "PROCESSING_ERROR", False, settings)
    finally:
        stopped.set()
        thread.join()
    return True


def _fail(
    repository: DocumentRepository, job: IngestionJob, code: str, retry: bool, settings: Settings
) -> None:
    try:
        repository.fail(job.id, job.attempts, code, retry, settings.ingestion_max_attempts)
    except Exception:
        # Leave the lease to expire so a database outage does not lose the job.
        logger.warning("Job update deferred", extra={"error_code": "QUEUE_UNAVAILABLE"})


def run(settings: Settings, stop: threading.Event) -> None:
    configure_logging(settings, service="p4-rag-worker")
    database = Database(settings)
    try:
        components = build_components(settings, database)
        if settings.ingestion_impl is Impl.STUB:
            logger.info("Worker started in stub mode; job processing is not implemented by stubs")
        else:
            logger.info("Worker started")
        beat()
        found_job = False
        # After a job, look for the next one at once. A stop signal waits for the current job.
        while not stop.wait(0 if found_job else POLL_SECONDS):
            beat()
            found_job = process_next_job(components, database, settings)
    finally:
        database.close()
    logger.info("Worker stopped")


def main() -> None:
    stop = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())
    run(load_settings(), stop)


if __name__ == "__main__":
    main()
