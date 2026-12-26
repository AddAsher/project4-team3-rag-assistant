"""M1 stubs: accept any upload without reading it, and pretend processing takes one status call."""

import threading
import uuid
from dataclasses import replace

from app.core.errors import NotFoundError
from app.domain.types import (
    DocumentState,
    DocumentStatus,
    DocumentUpload,
    ExtractedSection,
    Principal,
    SourceFormat,
)

STUB_CHUNK_COUNT = 3


class StubIngestionService:
    def __init__(self) -> None:
        self._documents: dict[str, DocumentStatus] = {}
        self._lock = threading.Lock()

    def submit(self, upload: DocumentUpload, principal: Principal) -> DocumentStatus:
        document = DocumentStatus(
            document_id=f"doc-stub-{uuid.uuid4()}",
            status=DocumentState.QUEUED,
            version=upload.source_version,
            chunk_count=0,
        )
        with self._lock:
            self._documents[document.document_id] = document
        return document

    def get_status(self, document_id: str, principal: Principal) -> DocumentStatus:
        with self._lock:
            document = replace(
                self._find(document_id),
                status=DocumentState.INDEXED,
                chunk_count=STUB_CHUNK_COUNT,
            )
            self._documents[document_id] = document
            return document

    def request_reindex(
        self, document_ids: list[str], principal: Principal
    ) -> list[DocumentStatus]:
        with self._lock:
            queued = [
                replace(self._find(document_id), status=DocumentState.REINDEX_QUEUED)
                for document_id in document_ids
            ]
            self._documents.update({document.document_id: document for document in queued})
            return queued

    def _find(self, document_id: str) -> DocumentStatus:
        document = self._documents.get(document_id)
        if document is None:
            raise NotFoundError()
        return document


class StubTextExtractor:
    def extract(self, content: bytes, source_format: SourceFormat) -> list[ExtractedSection]:
        return [
            ExtractedSection("[STUB] Text of the first page.", page=1, section="Introduction"),
            ExtractedSection("[STUB] Text of the second page.", page=2, section="Details"),
        ]
