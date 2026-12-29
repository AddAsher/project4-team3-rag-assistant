"""Validate uploads, store originals privately, and enqueue versioned work."""

import hashlib
import json
import os
import tempfile
import unicodedata
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import FileTooLargeError, ServiceUnavailableError, ValidationFailedError
from app.domain.types import DocumentState, DocumentStatus, DocumentUpload, JobState, Principal
from app.models.tables import Document, IngestionJob
from app.repositories.documents import latest, lock_document, lock_key, queue, status_of
from app.services.extraction import detect_format


def clean_filename(filename: str) -> str:
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if not unicodedata.category(char).startswith("C"))
    name = name.strip()
    if len(name) > 200:
        suffix = Path(name).suffix
        suffix = suffix if len(suffix) < 20 else ""
        name = name[: 200 - len(suffix)] + suffix
    if not name or name in {".", ".."}:
        raise ValidationFailedError()
    return name


class IngestionService:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database

    def submit(self, upload: DocumentUpload, principal: Principal) -> DocumentStatus:
        limit = self.settings.max_upload_mb * 1024 * 1024
        content = bytearray()
        while True:
            piece = upload.content.read(min(65536, limit + 1 - len(content)))
            if not piece:
                break
            content.extend(piece)
            if len(content) > limit:
                raise FileTooLargeError()
        detect_format(bytes(content), upload.filename)
        name = clean_filename(upload.filename)
        if upload.source_version < 1:
            raise ValidationFailedError()
        checksum = hashlib.sha256(content).hexdigest()
        target: Path | None = None
        temporary: Path | None = None
        try:
            with self.database.new_session() as session, session.begin():
                lock_key(session, json.dumps([name, upload.course_id]))
                previous = session.scalar(
                    select(Document)
                    .where(Document.source_name == name, Document.course_id == upload.course_id)
                    .order_by(Document.version.desc())
                    .limit(1)
                )
                document_id = previous.id if previous else f"doc-{uuid4()}"
                lock_document(session, document_id)
                if (
                    previous is not None
                    and previous.checksum == checksum
                    and previous.visibility == upload.visibility
                    and previous.status != DocumentState.FAILED
                ):
                    return status_of(session, previous)
                version = max(upload.source_version, previous.version + 1 if previous else 1)
                key = f"{document_id}/v{version}"
                target = self.settings.storage_dir / key
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
                temporary = None
                row = Document(
                    id=document_id,
                    version=version,
                    source_name=name,
                    source_type=upload.source_type,
                    checksum=checksum,
                    status=DocumentState.QUEUED,
                    visibility=upload.visibility,
                    course_id=upload.course_id,
                    object_key=key,
                    is_active=False,
                    created_by=principal.user_id,
                )
                session.add(row)
                session.flush()
                queue(session, row)
                result = DocumentStatus(document_id, DocumentState.QUEUED, version, 0)
            return result
        except Exception as exc:
            for path in (temporary, target):
                if path is not None:
                    path.unlink(missing_ok=True)
            if isinstance(exc, (SQLAlchemyError, OSError)):
                raise ServiceUnavailableError() from None
            raise

    def get_status(self, document_id: str, principal: Principal) -> DocumentStatus:
        try:
            with self.database.new_session() as session:
                return status_of(session, latest(session, document_id))
        except SQLAlchemyError:
            raise ServiceUnavailableError() from None

    def request_reindex(
        self, document_ids: list[str], principal: Principal
    ) -> list[DocumentStatus]:
        try:
            with self.database.new_session() as session, session.begin():
                for document_id in sorted(set(document_ids)):
                    lock_document(session, document_id)
                rows = {document_id: latest(session, document_id) for document_id in document_ids}
                for row in rows.values():
                    waiting = session.scalar(
                        select(IngestionJob.id)
                        .where(
                            IngestionJob.document_id == row.id,
                            IngestionJob.document_version == row.version,
                            IngestionJob.status.in_([JobState.QUEUED, JobState.PROCESSING]),
                        )
                        .limit(1)
                    )
                    if waiting is None:
                        row.status = DocumentState.REINDEX_QUEUED
                        queue(session, row)
                return [status_of(session, rows[document_id]) for document_id in document_ids]
        except SQLAlchemyError:
            raise ServiceUnavailableError() from None
