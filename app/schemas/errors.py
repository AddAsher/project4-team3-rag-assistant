"""The error body. Same fields, names and order as P3, so React handles both the same way."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FieldErrorItem(BaseModel):
    field: str
    message: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "timestamp": "2026-01-15T10:30:00Z",
                "status": 404,
                "code": "NOT_FOUND",
                "message": "The requested resource was not found",
                "path": "/api/v1/documents/doc-123",
                "traceId": "4f6c1d2e-8a53-4f5e-9a57-0a5d3b1f7c11",
                "fieldErrors": [],
            }
        }
    )

    timestamp: datetime
    status: int
    code: str
    message: str
    path: str
    # camelCase because this is P3's contract. For now it is the request id.
    traceId: str | None
    fieldErrors: list[FieldErrorItem]
