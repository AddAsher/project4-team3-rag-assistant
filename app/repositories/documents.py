"""M1 persistence helpers. Callers own the short transaction boundaries."""

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.database import Database
from app.core.errors import NotFoundError, ServiceUnavailableError
from app.domain.types import DocumentState, DocumentStatus, JobState
from app.models.tables import Chunk, Document, IngestionJob


def lock_key(session: Session, key: str) -> None:
    # Transaction advisory locks also cover the first upload, when no row exists to lock.
    number = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], signed=True)
    session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": number})


def lock_document(session: Session, document_id: str) -> None:
    lock_key(session, f"document:{document_id}")


def latest(session: Session, document_id: str) -> Document:
    row = session.scalar(
        select(Document)
        .where(Document.id == document_id)
        .order_by(Document.version.desc())
        .limit(1)
    )
    if row is None:
        raise NotFoundError()
    return row


def status_of(session: Session, row: Document) -> DocumentStatus:
    count = (
        session.scalar(
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.document_id == row.id, Chunk.document_version == row.version)
        )
        or 0
    )
    return DocumentStatus(row.id, DocumentState(row.status), row.version, count)


def queue(session: Session, row: Document) -> None:
    session.add(
        IngestionJob(
            document_id=row.id,
            document_version=row.version,
            status=JobState.QUEUED,
            error_code=None,
        )
    )


class DocumentRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def claim(self, max_attempts: int) -> tuple[IngestionJob, Document] | None:
        now = datetime.now(UTC)
        with self.database.new_session() as session, session.begin():
            job = session.scalar(
                select(IngestionJob)
                .where(
                    or_(
                        and_(
                            IngestionJob.status == JobState.QUEUED,
                            IngestionJob.next_attempt_at <= now,
                        ),
                        and_(
                            IngestionJob.status == JobState.PROCESSING,
                            IngestionJob.updated_at < now - timedelta(minutes=5),
                        ),
                    )
                )
                .order_by(IngestionJob.created_at, IngestionJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if job is None:
                return None
            row = session.get(Document, (job.document_id, job.document_version))
            if row is None:
                raise ServiceUnavailableError()
            if job.attempts >= max_attempts:
                job.status, job.error_code = JobState.FAILED, "ATTEMPTS_EXHAUSTED"
                row.status = DocumentState.FAILED
                return job, row
            job.status = JobState.PROCESSING
            job.attempts += 1
            job.updated_at = now
            row.status = DocumentState.PROCESSING
            return job, row

    def heartbeat(self, job_id: UUID, attempt: int) -> bool:
        with self.database.new_session() as session, session.begin():
            job = session.get(IngestionJob, job_id, with_for_update=True)
            if job is None or job.status != JobState.PROCESSING or job.attempts != attempt:
                return False
            job.updated_at = datetime.now(UTC)
            return True

    def complete(self, job_id: UUID, attempt: int) -> list[tuple[str, int]]:
        with self.database.new_session() as session, session.begin():
            # Every activation and reindex uses this document lock, even across versions.
            job = session.get(IngestionJob, job_id)
            if job is None:
                raise ServiceUnavailableError()
            lock_document(session, job.document_id)
            session.refresh(job, with_for_update=True)
            if job.status != JobState.PROCESSING or job.attempts != attempt:
                return []
            row = session.get(Document, (job.document_id, job.document_version))
            if row is None:
                raise ServiceUnavailableError()
            active = session.scalar(
                select(Document).where(Document.id == row.id, Document.is_active.is_(True))
            )
            obsolete: list[tuple[str, int]] = []
            if active is None or active.version <= row.version:
                if active is not None and active.version != row.version:
                    active.is_active = False
                    obsolete.append((active.id, active.version))
                    session.flush()  # Respect the partial unique index during activation.
                row.is_active = True
            else:
                obsolete.append((row.id, row.version))
            row.status = DocumentState.INDEXED
            job.status, job.error_code = JobState.DONE, None
            return obsolete

    def fail(self, job_id: UUID, attempt: int, code: str, retry: bool, max_attempts: int) -> None:
        with self.database.new_session() as session, session.begin():
            job = session.get(IngestionJob, job_id, with_for_update=True)
            if job is None or job.status != JobState.PROCESSING or job.attempts != attempt:
                return
            row = session.get(Document, (job.document_id, job.document_version))
            if row is None:
                raise ServiceUnavailableError()
            job.error_code = code
            if retry and job.attempts < max_attempts:
                job.status = JobState.QUEUED
                job.next_attempt_at = datetime.now(UTC) + timedelta(
                    seconds=min(30 * 2 ** (job.attempts - 1), 3600)
                )
                row.status = DocumentState.REINDEX_QUEUED if row.is_active else DocumentState.QUEUED
            else:
                job.status, row.status = JobState.FAILED, DocumentState.FAILED
