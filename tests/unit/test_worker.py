import signal
import threading

import pytest

from app.core.config import AppEnv, Settings, StartupError
from app.workers import ingestion_worker


def test_starts_and_stops(settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    stop = threading.Event()
    stop.set()
    ingestion_worker.run(settings, stop)
    logs = capsys.readouterr().out
    assert "not implemented" in logs
    assert "Worker stopped" in logs


def test_stop_signal_ends_the_loop(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    handlers = {}
    monkeypatch.setattr(
        signal, "signal", lambda number, handler: handlers.update({number: handler})
    )
    monkeypatch.setattr(ingestion_worker, "load_settings", lambda: settings)
    monkeypatch.setattr(ingestion_worker, "POLL_SECONDS", 0.01)
    timer = threading.Timer(0.05, lambda: handlers[signal.SIGTERM](signal.SIGTERM, None))
    timer.start()
    ingestion_worker.main()
    timer.join()


def test_worker_also_refuses_stubs_in_production(settings: Settings) -> None:
    live = settings.model_copy(update={"app_env": AppEnv.PRODUCTION})
    with pytest.raises(StartupError):
        ingestion_worker.run(live, threading.Event())
