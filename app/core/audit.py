"""The audit log in Postgres. It only ever inserts; there is no update or delete."""

import logging

from sqlalchemy.exc import SQLAlchemyError

from app.core.database import Database
from app.domain.types import AuditEvent
from app.models import AuditEventRow

WRITE_FAILED = "AUDIT_WRITE_FAILED"

logger = logging.getLogger(__name__)


class DatabaseAuditLog:
    """Uses its own transaction, so an event stays when the request itself fails."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def record(self, events: list[AuditEvent]) -> None:
        if not events:
            return
        try:
            with self._database.new_session.begin() as session:
                session.add_all(_to_row(event) for event in events)
        except SQLAlchemyError:
            # The request continues (docs/ASSUMPTIONS.md, A-29). The log line has the request id.
            logger.error(
                "%s audit event(s) not written: %s %s",
                len(events),
                events[0].action,
                events[0].outcome,
                exc_info=True,
                extra={"error_code": WRITE_FAILED},
            )


def _to_row(event: AuditEvent) -> AuditEventRow:
    return AuditEventRow(
        actor_id=event.actor_id,
        actor_roles=sorted(role.value for role in event.actor_roles),
        action=event.action,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        outcome=event.outcome.value,
        error_code=event.error_code,
        correlation_id=event.correlation_id,
    )
