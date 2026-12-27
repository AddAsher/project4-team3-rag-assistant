"""Background worker: python -m app.workers.ingestion_worker

It only starts, waits and stops for now. M1 fills in process_next_job, with the ingestion_job table
as the queue: SELECT ... FOR UPDATE SKIP LOCKED lets several workers run without taking the same job
(docs/ASSUMPTIONS.md, A-08).
"""

import logging
import signal
import tempfile
import threading
from pathlib import Path

from app.core.config import Settings, load_settings
from app.core.database import Database
from app.core.logging import configure_logging
from app.dependencies import Components, build_components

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
    return False


def run(settings: Settings, stop: threading.Event) -> None:
    configure_logging(settings, service="p4-rag-worker")
    database = Database(settings)
    try:
        components = build_components(settings, database)
        logger.info("Worker started. Job processing is not implemented yet (M1)")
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
