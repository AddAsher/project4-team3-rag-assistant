"""POST /api/v1/ask."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.audit import AuditedRoute
from app.core.errors import error_responses
from app.core.request_id import current_request_id
from app.core.security import require_roles
from app.dependencies import get_rag_service
from app.domain.interfaces import RagService
from app.domain.types import Principal, Role
from app.schemas.ask import AskRequest, AskResponse, Source

router = APIRouter(prefix="/api/v1", tags=["Ask"], route_class=AuditedRoute)

any_role = require_roles(Role.LEARNER, Role.TRAINER, Role.ADMIN)


@router.post(
    "/ask",
    summary="Ask a question about the approved course documents",
    # Leaves out page, section and session_id when there is no value, as in the guide's example.
    response_model_exclude_none=True,
    responses=error_responses(400, 401, 403, 429, 500, 503),
)
def ask(
    body: AskRequest,
    principal: Annotated[Principal, Depends(any_role)],
    rag: Annotated[RagService, Depends(get_rag_service)],
) -> AskResponse:
    """`grounded` is false and `sources` is empty when the documents don't hold the answer.

    Send the returned `session_id` with the next question to continue the conversation. With a
    `course_id`, only that course and documents without a course are searched.
    """
    result = rag.answer(body.question, principal, body.session_id, body.course_id)
    return AskResponse(
        answer=result.answer,
        sources=[
            Source(
                document=source.document,
                page=source.page,
                section=source.section,
                chunk_id=source.chunk_id,
            )
            for source in result.sources
        ],
        grounded=result.grounded,
        session_id=result.session_id,
        request_id=current_request_id() or "",
    )
