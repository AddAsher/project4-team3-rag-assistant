"""Error handling and request ids, on a small app with one route per case."""

import json
import logging
import sys

import pytest
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core import errors
from app.core.logging import JsonFormatter
from app.core.request_id import RequestIdMiddleware

SECRET = "do-not-leak-me"


def build_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(errors.UnhandledErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)
    errors.register_error_handlers(app)

    cases: dict[str, Exception] = {
        "forbidden": errors.ForbiddenError(),
        "missing": errors.NotFoundError(),
        "large": errors.FileTooLargeError(),
        "type": errors.UnsupportedFileError(),
        "limited": errors.RateLimitedError(retry_after_seconds=30),
        "down": errors.ServiceUnavailableError(),
        "database": OperationalError(f"SELECT '{SECRET}'", {}, Exception(SECRET)),
        "crash": ValueError(SECRET),
    }

    @app.get("/raise/{case}")
    def raise_case(case: str) -> None:
        raise cases[case]

    @app.get("/number")
    def number(value: int = Query()) -> int:
        return value

    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return build_client()


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/raise/forbidden", 403, "FORBIDDEN"),
        ("/raise/missing", 404, "NOT_FOUND"),
        ("/nowhere", 404, "NOT_FOUND"),
        ("/raise/large", 413, "FILE_TOO_LARGE"),
        ("/raise/type", 415, "UNSUPPORTED_FILE_TYPE"),
        ("/raise/limited", 429, "RATE_LIMITED"),
        ("/raise/down", 503, "SERVICE_UNAVAILABLE"),
        ("/raise/database", 503, "SERVICE_UNAVAILABLE"),
        ("/raise/crash", 500, "INTERNAL_ERROR"),
    ],
)
def test_error_body(client: TestClient, path: str, status: int, code: str) -> None:
    response = client.get(path, headers={"X-Request-Id": "req-1"})
    body = response.json()
    assert response.status_code == status
    assert list(body) == [
        "timestamp",
        "status",
        "code",
        "message",
        "path",
        "traceId",
        "fieldErrors",
    ]
    assert (body["status"], body["code"], body["path"]) == (status, code, path)
    assert body["traceId"] == response.headers["X-Request-Id"] == "req-1"
    assert SECRET not in response.text
    assert "Error" not in response.text.replace("fieldErrors", "")


def test_extra_headers(client: TestClient) -> None:
    assert client.get("/raise/limited").headers["Retry-After"] == "30"
    wrong_method = client.post("/number")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["code"] == "METHOD_NOT_ALLOWED"
    assert wrong_method.headers["Allow"] == "GET"


def test_validation_error_does_not_echo_the_value(client: TestClient) -> None:
    response = client.get("/number", params={"value": SECRET})
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_FAILED"
    assert response.json()["fieldErrors"][0]["field"] == "value"
    assert SECRET not in response.text


@pytest.mark.parametrize("bad", ["a" * 65, "has space", "semi;colon", ""])
def test_unsafe_request_id_is_replaced(client: TestClient, bad: str) -> None:
    returned = client.get("/nowhere", headers={"X-Request-Id": bad}).headers["X-Request-Id"]
    assert returned != bad
    assert len(returned) == 36


def test_logs_are_json_without_exception_text() -> None:
    try:
        raise ValueError(SECRET)
    except ValueError:
        record = logging.LogRecord(
            "x", logging.ERROR, __file__, 1, "Failed %s", ("once",), sys.exc_info()
        )
    record.error_code = "INTERNAL_ERROR"
    line = JsonFormatter("p4-rag-api", "test").format(record)
    entry = json.loads(line)
    assert entry["message"] == "Failed once"
    assert entry["error_code"] == "INTERNAL_ERROR"
    assert entry["exception"] == "ValueError"
    assert (entry["service"], entry["environment"]) == ("p4-rag-api", "test")
    assert SECRET not in line
