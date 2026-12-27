"""The whole API over HTTP, with the stubs. No database needed."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import AppEnv, Settings
from app.core.database import Database
from app.core.errors import FileTooLargeError
from app.dependencies import build_components, get_ingestion_service, get_rag_service
from app.main import create_app
from app.stubs.p3 import PYTHON_COURSE_ID
from tests.conftest import OTHER_USER_ID

Auth = Callable[..., dict[str, str]]

FORM = {"source_type": "course_material", "visibility": "general", "source_version": "1"}
FILE = {"file": ("guide.md", b"# Guide", "text/markdown")}
QUESTION = {"question": "What are the prerequisites?"}


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_ready_without_a_database(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.parametrize("role", ["LEARNER", "TRAINER", "ADMIN"])
def test_ask(client: TestClient, auth: Auth, role: str) -> None:
    headers = auth(role) | {"X-Request-Id": "req-9"}
    response = client.post("/api/v1/ask", json=QUESTION, headers=headers)
    body = response.json()
    assert response.status_code == 200
    assert set(body) == {"answer", "sources", "grounded", "session_id", "request_id"}
    assert body["grounded"] is True
    assert body["sources"][0] == {
        "document": "java-fundamentals-guide.pdf",
        "page": 1,
        "section": "Prerequisites",
        "chunk_id": "doc-stub-java-fundamentals-guide-v1-c0000",
    }
    assert body["request_id"] == response.headers["X-Request-Id"] == "req-9"


def test_learner_never_sees_trainer_sources(client: TestClient, auth: Auth) -> None:
    def documents(role: str) -> set[str]:
        body = client.post("/api/v1/ask", json=QUESTION, headers=auth(role)).json()
        return {source["document"] for source in body["sources"]}

    assert "trainer-handbook.md" in documents("TRAINER")
    assert documents("LEARNER") == {"java-fundamentals-guide.pdf", "learning-policy.md"}


def test_ask_abstains(client: TestClient, auth: Auth) -> None:
    body = client.post(
        "/api/v1/ask", json={"question": "please abstain"}, headers=auth("LEARNER")
    ).json()
    assert (body["grounded"], body["sources"]) == (False, [])


def test_session_belongs_to_the_user(client: TestClient, auth: Auth) -> None:
    def ask(headers: dict[str, str], **extra: str) -> str:
        response = client.post("/api/v1/ask", json=QUESTION | extra, headers=headers)
        session_id: str = response.json()["session_id"]
        return session_id

    mine = ask(auth("LEARNER"))
    assert ask(auth("LEARNER"), session_id=mine) == mine
    assert ask(auth("LEARNER", sub=OTHER_USER_ID), session_id=mine) != mine


def test_learner_cannot_name_another_course(client: TestClient, auth: Auth) -> None:
    body = QUESTION | {"course_id": PYTHON_COURSE_ID}
    assert client.post("/api/v1/ask", json=body, headers=auth("LEARNER")).status_code == 403
    assert client.post("/api/v1/ask", json=body, headers=auth("TRAINER")).status_code == 200


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({}, "question"),
        ({"question": "  a  "}, "question"),
        ({"question": "x" * 4001}, "question"),
        (QUESTION | {"role": "ADMIN"}, "role"),
        (QUESTION | {"user_id": "someone"}, "user_id"),
        (QUESTION | {"visibility": "trainer"}, "visibility"),
    ],
)
def test_invalid_ask(client: TestClient, auth: Auth, body: dict[str, str], field: str) -> None:
    response = client.post("/api/v1/ask", json=body, headers=auth("LEARNER"))
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_FAILED"
    assert [error["field"] for error in response.json()["fieldErrors"]] == [field]


def test_question_is_trimmed_and_limits_are_inclusive(client: TestClient, auth: Auth) -> None:
    for question in ("  abc  ", "x" * 4000):
        body = {"question": question}
        assert client.post("/api/v1/ask", json=body, headers=auth("LEARNER")).status_code == 200


def test_broken_json(client: TestClient, auth: Auth) -> None:
    headers = auth("LEARNER") | {"Content-Type": "application/json"}
    response = client.post("/api/v1/ask", content='{"question": secret', headers=headers)
    assert response.status_code == 400
    assert "secret" not in response.text


def test_upload_status_and_reindex(client: TestClient, auth: Auth) -> None:
    admin = auth("ADMIN")
    accepted = client.post("/api/v1/documents", data=FORM, files=FILE, headers=admin)
    assert accepted.status_code == 202
    document_id = accepted.json()["document_id"]
    status_url = f"/api/v1/documents/{document_id}"
    assert accepted.json() == {
        "document_id": document_id,
        "status": "QUEUED",
        "status_url": status_url,
    }
    indexed = {"document_id": document_id, "status": "INDEXED", "version": 1, "chunk_count": 3}
    assert client.get(status_url, headers=admin).json() == indexed

    ids = {"document_ids": [document_id]}
    queued = client.post("/api/v1/reindex", json=ids, headers=admin)
    assert queued.status_code == 202
    assert queued.json()["documents"][0]["status"] == "REINDEX_QUEUED"
    assert client.get(status_url, headers=admin).json() == indexed


@pytest.mark.parametrize("role", ["LEARNER", "TRAINER"])
def test_document_endpoints_are_admin_only(client: TestClient, auth: Auth, role: str) -> None:
    headers = auth(role)
    responses = [
        client.post("/api/v1/documents", data=FORM, files=FILE, headers=headers),
        client.get("/api/v1/documents/doc-1", headers=headers),
        client.post("/api/v1/reindex", json={"document_ids": ["doc-1"]}, headers=headers),
    ]
    assert [r.status_code for r in responses] == [403, 403, 403]


def test_every_api_route_needs_a_token(app: FastAPI, client: TestClient) -> None:
    """Covers routes that are added later, too."""
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if path.startswith("/health"):
            continue
        for method in operations:
            response = client.request(method, path.replace("{document_id}", "doc-1"))
            assert (response.status_code, response.json()["code"]) == (401, "UNAUTHORIZED")
            assert response.headers["WWW-Authenticate"] == "Bearer"
            checked += 1
    assert checked == 4


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"visibility": "course"}, "course_id"),
        ({"visibility": "course", "course_id": "  "}, "course_id"),
        ({"visibility": "learner-private"}, "visibility"),
        ({"source_type": "gossip"}, "source_type"),
        ({"source_version": "0"}, "source_version"),
    ],
)
def test_invalid_upload(
    client: TestClient, auth: Auth, changes: dict[str, str], field: str
) -> None:
    response = client.post(
        "/api/v1/documents", data=FORM | changes, files=FILE, headers=auth("ADMIN")
    )
    assert response.status_code == 400
    assert [error["field"] for error in response.json()["fieldErrors"]] == [field]


def test_upload_needs_a_file(client: TestClient, auth: Auth) -> None:
    response = client.post("/api/v1/documents", data=FORM, headers=auth("ADMIN"))
    assert response.status_code == 400
    assert response.json()["fieldErrors"][0]["field"] == "file"


@pytest.mark.parametrize(
    "ids", [[], ["a", "a"], ["a", " a "], [""], [str(n) for n in range(51)], "doc-1"]
)
def test_invalid_reindex(client: TestClient, auth: Auth, ids: Any) -> None:
    response = client.post("/api/v1/reindex", json={"document_ids": ids}, headers=auth("ADMIN"))
    assert response.status_code == 400


def test_unknown_documents(client: TestClient, auth: Auth) -> None:
    admin = auth("ADMIN")
    assert client.get("/api/v1/documents/nope", headers=admin).status_code == 404
    body = {"document_ids": ["nope"]}
    assert client.post("/api/v1/reindex", json=body, headers=admin).status_code == 404


class Broken:
    def answer(self, *_: object) -> None:
        raise RuntimeError("secret question text")

    def submit(self, *_: object) -> None:
        raise FileTooLargeError()


def test_services_can_be_overridden(
    app: FastAPI, client: TestClient, auth: Auth, capsys: pytest.CaptureFixture[str]
) -> None:
    app.dependency_overrides[get_rag_service] = Broken
    app.dependency_overrides[get_ingestion_service] = Broken
    crash = client.post("/api/v1/ask", json=QUESTION, headers=auth("LEARNER"))
    assert (crash.status_code, crash.json()["code"]) == (500, "INTERNAL_ERROR")
    assert "secret question text" not in crash.text + capsys.readouterr().out
    large = client.post("/api/v1/documents", data=FORM, files=FILE, headers=auth("ADMIN"))
    assert large.json()["code"] == "FILE_TOO_LARGE"


def test_cors(client: TestClient) -> None:
    def allowed(origin: str) -> str | None:
        return client.get("/health", headers={"Origin": origin}).headers.get(
            "Access-Control-Allow-Origin"
        )

    assert allowed("http://localhost:5173") == "http://localhost:5173"
    assert allowed("http://evil.test") is None


def test_openapi_documents_errors_and_authorize(app: FastAPI, client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    schema = app.openapi()
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    responses = schema["paths"]["/api/v1/ask"]["post"]["responses"]
    assert {"200", "400", "401", "403", "429", "503"} <= set(responses)
    assert "422" not in str(schema["paths"])
    assert "HTTPValidationError" not in str(schema)


def test_docs_are_off_in_production(settings: Settings, offline_database: Database) -> None:
    stubs = build_components(settings, offline_database)
    live = settings.model_copy(update={"app_env": AppEnv.PRODUCTION, "jwks_file": None})
    client = TestClient(create_app(live, stubs))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_logs_hold_no_token_or_question(
    settings: Settings, auth: Auth, capsys: pytest.CaptureFixture[str]
) -> None:
    client = TestClient(create_app(settings))
    headers = auth("ADMIN")
    client.post("/api/v1/ask", json={"question": "my private question"}, headers=headers)
    client.post("/api/v1/ask?q=private", json={"question": "x"}, headers=headers)
    client.post("/api/v1/documents", data=FORM, files=FILE, headers=headers)
    logs = capsys.readouterr().out
    assert "POST /api/v1/ask -> 200" in logs
    assert "private" not in logs
    assert "# Guide" not in logs
    assert headers["Authorization"].removeprefix("Bearer ") not in logs
