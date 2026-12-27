"""JSON logs, one object per line.

Never log tokens, keys, questions, answers or document text. Exceptions are logged as their type
and stack positions only, because exception messages can contain SQL values or user input.
"""

import json
import logging
import sys
import traceback
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.request_id import current_request_id


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str, environment: str) -> None:
        super().__init__()
        self._service = service
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self._service,
            "environment": self._environment,
            "request_id": current_request_id(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        error_code = getattr(record, "error_code", None)
        if error_code is not None:
            entry["error_code"] = error_code
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception"] = record.exc_info[0].__name__
            entry["stack"] = [
                f"{frame.filename}:{frame.lineno} in {frame.name}"
                for frame in traceback.extract_tb(record.exc_info[2])
            ]
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(settings: Settings, service: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service, settings.app_env.value))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level.value)

    # Send uvicorn's own logs through the same handler.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    # RequestIdMiddleware writes the access log; uvicorn's version includes the query string.
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False
    # These log request details at INFO or DEBUG.
    for name in ("httpx", "httpx2", "httpcore", "httpcore2", "python_multipart"):
        logging.getLogger(name).setLevel(logging.WARNING)
