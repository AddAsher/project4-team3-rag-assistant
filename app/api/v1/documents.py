"""Upload and status. ADMIN only (docs/ASSUMPTIONS.md, A-09)."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Request, UploadFile

from app.api.audit import AuditedRoute
from app.core.errors import ValidationFailedError, error_responses
from app.core.security import require_roles
from app.dependencies import get_ingestion_service
from app.domain.interfaces import IngestionService
from app.domain.types import (
    DocumentStatus,
    DocumentUpload,
    Principal,
    Role,
    SourceType,
    Visibility,
)
from app.schemas.ask import Identifier
from app.schemas.documents import DocumentAccepted, DocumentStatusResponse
from app.schemas.errors import FieldErrorItem

router = APIRouter(prefix="/api/v1", tags=["Documents"], route_class=AuditedRoute)

admin_only = require_roles(Role.ADMIN)


def to_accepted(request: Request, document: DocumentStatus) -> DocumentAccepted:
    return DocumentAccepted(
        document_id=document.document_id,
        status=document.status,
        status_url=request.app.url_path_for(
            "get_document_status", document_id=document.document_id
        ),
    )


@router.post(
    "/documents",
    status_code=202,
    summary="Upload an approved document",
    responses=error_responses(400, 401, 403, 413, 415, 500, 503),
)
def upload_document(
    request: Request,
    principal: Annotated[Principal, Depends(admin_only)],
    ingestion: Annotated[IngestionService, Depends(get_ingestion_service)],
    file: Annotated[UploadFile, File(description="PDF, Markdown, text or approved HTML")],
    source_type: Annotated[SourceType, Form()],
    visibility: Annotated[
        Visibility,
        Form(
            description="`general`: any signed-in user. `course`: enrolled learners, trainers and "
            "admins. `trainer`: trainers and admins."
        ),
    ],
    source_version: Annotated[int, Form(ge=1, le=1_000_000, examples=[1])],
    course_id: Annotated[
        Identifier | None, Form(description="Required when visibility is `course`")
    ] = None,
) -> DocumentAccepted:
    """Processing continues in the background. Follow it with `status_url`."""
    if visibility is Visibility.COURSE and course_id is None:
        raise ValidationFailedError(
            field_errors=[
                FieldErrorItem(field="course_id", message="Required when visibility is course")
            ]
        )
    upload = DocumentUpload(
        filename=file.filename or "",
        content=file.file,
        source_type=source_type,
        visibility=visibility,
        course_id=course_id,
        source_version=source_version,
    )
    return to_accepted(request, ingestion.submit(upload, principal))


@router.get(
    "/documents/{document_id}",
    name="get_document_status",
    summary="Processing status of a document",
    responses=error_responses(400, 401, 403, 404, 500, 503),
)
def get_document_status(
    document_id: Annotated[str, Path(max_length=100)],
    principal: Annotated[Principal, Depends(admin_only)],
    ingestion: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> DocumentStatusResponse:
    document = ingestion.get_status(document_id, principal)
    return DocumentStatusResponse(
        document_id=document.document_id,
        status=document.status,
        version=document.version,
        chunk_count=document.chunk_count,
    )
