"""Background worker: python -m app.workers.ingestion_worker

It only starts, waits and stops for now. M1 adds the processing in the loop below, with the
ingestion_job table as the queue: SELECT ... FOR UPDATE SKIP LOCKED lets several workers run
without taking the same job (docs/ASSUMPTIONS.md, A-08).
"""

import logging
import signal
import threading

from app.core.config import Settings, load_settings
from app.core.logging import configure_logging
from app.dependencies import build_components

POLL_SECONDS = 1.0

logger = logging.getLogger(__name__)


def run(settings: Settings, stop: threading.Event) -> None:
    configure_logging(settings, service="p4-rag-worker")
    # M1: use the extractor, chunker, embeddings and vector_store from here.
    build_components(settings)
    logger.info("Worker started. Job processing is not implemented yet (M1)")
    while not stop.wait(POLL_SECONDS):
        pass  # M1: take the next job and process it. Finish the current job before stopping.
    logger.info("Worker stopped")


def main() -> None:
    stop = threading.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signal_number, lambda *_: stop.set())
    run(load_settings(), stop)


if __name__ == "__main__":
    main()
