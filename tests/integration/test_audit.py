"""Which requests leave an audit event, and what is in it."""

import logging
import uuid
from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.audit import DatabaseAuditLog
from app.core.config import Settings
from app.core.database import Database
from app.core.errors import UnsupportedFileError
from app.dependencies import get_ingestion_service, get_rag_service
from app.domain.types import AuditEvent, AuditOutcome, Role
from app.main import create_app
from app.models import AuditEventRow
from app.stubs.p3 import PYTHON_COURSE_ID
from tests.conftest import USER_ID, RecordingAuditLog

Auth = Callable[..., dict[str, str]]

FORM = {"source_type": "course_material", "visibility": "general", "source_version": "1"}
FILE = {"file": ("private-name.md", b"# Private text", "text/markdown")}
QUESTION = {"question": "my private question"}
SUCCESS, DENIED, FAILED = AuditOutcome.SUCCESS, AuditOutcome.DENIED, AuditOutcome.FAILED


def upload(client: TestClient, headers: dict[str, str], **changes: str) -> str:
    response = client.post("/api/v1/documents", data=FORM | changes, files=FILE, headers=headers)
    return str(response.json().get("document_id"))


def test_accepted_upload(client: TestClient, auth: Auth, audit_log: RecordingAuditLog) -> None:
    document_id = upload(client, auth("ADMIN") | {"X-Request-Id": "req-7"})
    assert audit_log.events == [
        AuditEvent(
            actor_id=UUID(USER_ID),
            actor_roles=frozenset({Role.ADMIN}),
            action="document.upload",
            resource_type="document",
            resource_id=document_id,
            outcome=SUCCESS,
            error_code=None,
            correlation_id="req-7",
        )
    ]


@pytest.mark.parametrize(
    ("role", "changes", "outcome", "code"),
    [
        ("LEARNER", {}, DENIED, "FORBIDDEN"),
        ("ADMIN", {"source_type": "gossip"}, FAILED, "VALIDATION_FAILED"),
        ("ADMIN", {"visibility": "course"}, FAILED, "VALIDATION_FAILED"),
    ],
)
def test_upload_that_is_not_accepted(
    client: TestClient,
    auth: Auth,
    audit_log: RecordingAuditLog,
    role: str,
    changes: dict[str, str],
    outcome: AuditOutcome,
    code: str,
) -> None:
    upload(client, auth(role), **changes)
    [event] = audit_log.events
    assert (event.action, event.resource_id) == ("document.upload", None)
    assert (event.outcome, event.error_code) == (outcome, code)
    assert event.actor_roles == {Role(role)}


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (UnsupportedFileError(), "UNSUPPORTED_FILE_TYPE"),
        (OperationalError("SELECT", {}, Exception()), "SERVICE_UNAVAILABLE"),
        (RuntimeError("private"), "INTERNAL_ERROR"),
    ],
)
def test_upload_that_the_service_fails(
    app: FastAPI,
    client: TestClient,
    auth: Auth,
    audit_log: RecordingAuditLog,
    error: Exception,
    code: str,
) -> None:
    class Failing:
        def submit(self, *_: object) -> None:
            raise error

    app.dependency_overrides[get_ingestion_service] = Failing
    upload(client, auth("ADMIN"))
    [event] = audit_log.events
    assert (event.outcome, event.error_code) == (FAILED, code)


def test_reindex_has_one_event_per_document(
    client: TestClient, auth: Auth, audit_log: RecordingAuditLog
) -> None:
    ids = [upload(client, auth("ADMIN")) for _ in range(2)]
    audit_log.events.clear()

    def reindex(role: str, document_ids: list[str]) -> list[tuple[str | None, str, str | None]]:
        client.post("/api/v1/reindex", json={"document_ids": document_ids}, headers=auth(role))
        found = [(e.resource_id, e.outcome, e.error_code) for e in audit_log.events]
        assert {e.action for e in audit_log.events} == {"document.reindex"}
        audit_log.events.clear()
        return found

    assert reindex("ADMIN", ids) == [(i, SUCCESS, None) for i in ids]
    assert reindex("TRAINER", ids) == [(i, DENIED, "FORBIDDEN") for i in ids]
    assert reindex("ADMIN", [*ids, "nope"]) == [(i, FAILED, "NOT_FOUND") for i in [*ids, "nope"]]
    # The list itself is not valid, so there are no documents to name.
    assert reindex("ADMIN", []) == [(None, FAILED, "VALIDATION_FAILED")]


def test_status_only_when_refused(
    client: TestClient, auth: Auth, audit_log: RecordingAuditLog
) -> None:
    document_id = upload(client, auth("ADMIN"))
    audit_log.events.clear()
    client.get(f"/api/v1/documents/{document_id}", headers=auth("ADMIN"))
    client.get("/api/v1/documents/nope", headers=auth("ADMIN"))
    assert audit_log.events == []
    client.get(f"/api/v1/documents/{document_id}", headers=auth("LEARNER"))
    [event] = audit_log.events
    assert (event.action, event.resource_id) == ("document.status", document_id)
    assert (event.outcome, event.error_code) == (DENIED, "FORBIDDEN")


def test_ask_only_when_refused(
    app: FastAPI, client: TestClient, auth: Auth, audit_log: RecordingAuditLog
) -> None:
    client.post("/api/v1/ask", json=QUESTION, headers=auth("LEARNER"))
    client.post("/api/v1/ask", json={}, headers=auth("LEARNER"))
    assert audit_log.events == []

    client.post(
        "/api/v1/ask", json=QUESTION | {"course_id": PYTHON_COURSE_ID}, headers=auth("LEARNER")
    )
    client.post("/api/v1/ask", json=QUESTION, headers=auth("GUEST"))
    other_course, no_role = audit_log.events
    assert (other_course.action, other_course.resource_type) == ("ask", "course")
    assert (other_course.resource_id, other_course.outcome) == (PYTHON_COURSE_ID, DENIED)
    assert (no_role.resource_id, no_role.actor_roles) == (None, frozenset())
    assert "private" not in repr(audit_log.events)

    audit_log.events.clear()
    app.dependency_overrides[get_rag_service] = object  # fails with a 500
    client.post("/api/v1/ask", json=QUESTION, headers=auth("LEARNER"))
    assert audit_log.events == []


def test_no_trusted_actor_no_event(client: TestClient, audit_log: RecordingAuditLog) -> None:
    upload(client, {})
    upload(client, {"Authorization": "Bearer not-a-token"})
    client.get("/api/v1/documents/doc-1")
    assert audit_log.events == []


@pytest.mark.parametrize("text_as_id", ["my private question", "private-name.pdf", "x" * 101])
def test_text_is_not_stored_as_an_id(
    client: TestClient, auth: Auth, audit_log: RecordingAuditLog, text_as_id: str
) -> None:
    client.get(f"/api/v1/documents/{text_as_id}", headers=auth("LEARNER"))
    body = {"document_ids": [text_as_id]}
    client.post("/api/v1/reindex", json=body, headers=auth("LEARNER"))
    assert [event.resource_id for event in audit_log.events] == [None, None]


def test_a_failed_write_does_not_stop_the_request(
    settings: Settings, auth: Auth, capsys: pytest.CaptureFixture[str]
) -> None:
    client = TestClient(create_app(settings))  # its database doesn't exist
    headers = auth("ADMIN") | {"X-Request-Id": "req-8"}
    response = client.post("/api/v1/documents", data=FORM, files=FILE, headers=headers)
    assert response.status_code == 202
    [line] = [line for line in capsys.readouterr().out.splitlines() if "AUDIT_WRITE_FAILED" in line]
    assert '"level": "ERROR"' in line
    assert '"request_id": "req-8"' in line
    assert "private" not in line.lower()


# --- On a real Postgres -----------------------------------------------------------------------


@pytest.fixture
def migrated(database: Database, alembic_config: Config) -> Iterator[Database]:
    command.upgrade(alembic_config, "head")
    yield database
    with database.new_session() as session:
        session.execute(text("TRUNCATE audit_event"))
        session.commit()


@pytest.mark.integration
def test_events_are_stored(
    settings: Settings, auth: Auth, migrated: Database, database_url: str
) -> None:
    app = create_app(
        settings.model_copy(update={"database_url": type(settings.database_url)(database_url)})
    )
    client = TestClient(app)
    document_id = upload(client, auth("ADMIN") | {"X-Request-Id": "req-1"})
    # The request fails, but its event stays.
    upload(client, auth("LEARNER"))
    app.state.database.close()

    with migrated.new_session() as session:
        rows = session.scalars(select(AuditEventRow).order_by(AuditEventRow.occurred_at)).all()
        stored = session.execute(text("SELECT audit_event::text FROM audit_event")).all()
    accepted, refused = rows
    assert accepted.actor_id == UUID(USER_ID)
    assert (accepted.actor_roles, accepted.resource_id) == (["ADMIN"], document_id)
    assert (accepted.outcome, accepted.error_code) == ("SUCCESS", None)
    assert accepted.correlation_id == "req-1"
    assert (refused.outcome, refused.error_code) == ("DENIED", "FORBIDDEN")
    assert "private" not in str(stored).lower()


@pytest.mark.integration
def test_unknown_outcomes_are_rejected(migrated: Database) -> None:
    row = AuditEventRow(
        actor_id=uuid.uuid4(), actor_roles=[], action="ask", resource_type="course", outcome="MAYBE"
    )
    with migrated.new_session() as session, pytest.raises(IntegrityError, match="outcome"):
        session.add(row)
        session.flush()


def test_writing_nothing_needs_no_database(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR):
        DatabaseAuditLog(Database(settings)).record([])
    assert caplog.records == []
