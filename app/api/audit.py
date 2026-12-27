"""Writes an audit event for the requests in AUDIT_RULES, after the route succeeded or failed.

The actor comes only from the verified token. Without one there is no trusted actor and no event;
the normal logs cover those requests. Questions, file names and document text are never stored.
"""

import json
import re
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.core.errors import ForbiddenError, error_code_of
from app.core.request_id import current_request_id
from app.domain.interfaces import AuditLog
from app.domain.types import AuditEvent, AuditOutcome, Principal
from app.schemas.ask import AskRequest
from app.schemas.documents import ReindexRequest

# Ids come from the caller, who could send any text instead. No dots, to rule out file names.
_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")

# The ids of the resources of a request. The response is None when the request failed.
FindIds = Callable[[Request, Response | None], Awaitable[list[str | None]]]


def _safe(value: str | None) -> str | None:
    return value if value is not None and _ID.fullmatch(value) else None


async def _uploaded_document(_: Request, response: Response | None) -> list[str | None]:
    return [None if response is None else json.loads(bytes(response.body))["document_id"]]


async def _document_in_path(request: Request, _: Response | None) -> list[str | None]:
    return [_safe(request.path_params["document_id"])]


async def _documents_in_body(request: Request, _: Response | None) -> list[str | None]:
    try:
        body = ReindexRequest.model_validate_json(await request.body())
    except ValidationError:
        return [None]
    return [_safe(document_id) for document_id in body.document_ids]


async def _course_in_body(request: Request, _: Response | None) -> list[str | None]:
    try:
        return [_safe(AskRequest.model_validate_json(await request.body()).course_id)]
    except ValidationError:
        return [None]


@dataclass(frozen=True)
class _Rule:
    action: str
    resource_type: str
    find_ids: FindIds
    only_when_denied: bool = False


# By the name of the route function.
AUDIT_RULES = {
    "upload_document": _Rule("document.upload", "document", _uploaded_document),
    "reindex": _Rule("document.reindex", "document", _documents_in_body),
    "get_document_status": _Rule(
        "document.status", "document", _document_in_path, only_when_denied=True
    ),
    "ask": _Rule("ask", "course", _course_in_body, only_when_denied=True),
}


class AuditedRoute(APIRoute):
    """Use as `route_class` of a router. A route without a rule fails at startup."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        rule = AUDIT_RULES[self.name]
        handle = super().get_route_handler()

        async def audited(request: Request) -> Response:
            try:
                response = await handle(request)
            except Exception as exc:
                denied = isinstance(exc, ForbiddenError)
                outcome = AuditOutcome.DENIED if denied else AuditOutcome.FAILED
                await _record(rule, request, None, outcome, error_code_of(exc))
                raise
            await _record(rule, request, response, AuditOutcome.SUCCESS, None)
            return response

        return audited


async def _record(
    rule: _Rule,
    request: Request,
    response: Response | None,
    outcome: AuditOutcome,
    error_code: str | None,
) -> None:
    principal: Principal | None = getattr(request.state, "principal", None)
    if principal is None or (rule.only_when_denied and outcome is not AuditOutcome.DENIED):
        return
    events = [
        AuditEvent(
            actor_id=principal.user_id,
            actor_roles=principal.roles,
            action=rule.action,
            resource_type=rule.resource_type,
            resource_id=resource_id,
            outcome=outcome,
            error_code=error_code,
            correlation_id=current_request_id(),
        )
        for resource_id in await rule.find_ids(request, response)
    ]
    audit_log: AuditLog = request.app.state.audit_log
    await run_in_threadpool(audit_log.record, events)
