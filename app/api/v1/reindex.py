"""POST /api/v1/reindex. ADMIN only (docs/ASSUMPTIONS.md, A-09)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.audit import AuditedRoute
from app.api.v1.documents import admin_only, to_accepted
from app.core.errors import error_responses
from app.dependencies import get_ingestion_service
from app.domain.interfaces import IngestionService
from app.domain.types import Principal
from app.schemas.documents import ReindexRequest, ReindexResponse

router = APIRouter(prefix="/api/v1", tags=["Documents"], route_class=AuditedRoute)


@router.post(
    "/reindex",
    status_code=202,
    summary="Rebuild the chunks and embeddings of documents",
    responses=error_responses(400, 401, 403, 404, 500, 503),
)
def reindex(
    request: Request,
    body: ReindexRequest,
    principal: Annotated[Principal, Depends(admin_only)],
    ingestion: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> ReindexResponse:
    """If one id is unknown the answer is 404 and nothing is queued."""
    documents = ingestion.request_reindex(body.document_ids, principal)
    return ReindexResponse(documents=[to_accepted(request, document) for document in documents])
