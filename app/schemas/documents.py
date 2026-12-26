"""Requests and responses of the document endpoints (section 5.2 of the guide)."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.types import DocumentState
from app.schemas.ask import Identifier


class DocumentAccepted(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "document_id": "doc-123",
                "status": "QUEUED",
                "status_url": "/api/v1/documents/doc-123",
            }
        }
    )

    document_id: str
    status: DocumentState
    status_url: str


class DocumentStatusResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "document_id": "doc-123",
                "status": "INDEXED",
                "version": 1,
                "chunk_count": 42,
            }
        }
    )

    document_id: str
    status: DocumentState
    version: int
    chunk_count: int


class ReindexRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"example": {"document_ids": ["doc-123", "doc-124"]}}
    )

    document_ids: Annotated[list[Identifier], Field(min_length=1, max_length=50)]

    @field_validator("document_ids")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Each document id may appear only once")
        return value


class ReindexResponse(BaseModel):
    documents: list[DocumentAccepted]
