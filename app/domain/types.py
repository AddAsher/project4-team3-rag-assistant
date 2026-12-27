"""Data that passes between modules. Frozen: create a new object instead of changing one."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import BinaryIO
from uuid import UUID


class Role(StrEnum):
    """P3's roles."""

    LEARNER = "LEARNER"
    TRAINER = "TRAINER"
    ADMIN = "ADMIN"


class Visibility(StrEnum):
    """Who may see a document (docs/ASSUMPTIONS.md, A-06)."""

    GENERAL = "general"  # any signed-in user
    COURSE = "course"  # enrolled learners, trainers and admins
    TRAINER = "trainer"  # trainers and admins


class SourceType(StrEnum):
    """What a document is about: the kinds of approved content in section 1.1 of the guide."""

    TRAINING_PROGRAMME = "training_programme"
    COURSE_MATERIAL = "course_material"
    LEARNING_POLICY = "learning_policy"
    TECHNICAL_DOCUMENTATION = "technical_documentation"
    LEARNER_GUIDANCE = "learner_guidance"


class SourceFormat(StrEnum):
    """The file format, detected by M1 from the content and not trusted from the browser."""

    PDF = "pdf"
    MARKDOWN = "markdown"
    TEXT = "text"
    HTML = "html"


class DocumentState(StrEnum):
    """The document lifecycle (section 4.3 of the guide)."""

    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    INDEXED = "INDEXED"
    FAILED = "FAILED"
    REINDEX_QUEUED = "REINDEX_QUEUED"
    DELETED = "DELETED"


class JobState(StrEnum):
    """One job in the worker's queue."""

    QUEUED = "QUEUED"  # also while it waits for its next attempt
    PROCESSING = "PROCESSING"
    DONE = "DONE"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Principal:
    """The signed-in user, built only from a verified token."""

    user_id: UUID
    roles: frozenset[Role]
    # For calls to P3 on the user's behalf (M6). Hidden from repr so it can't reach a log.
    access_token: str = field(repr=False)


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    DENIED = "DENIED"  # the user may not do this (403)
    FAILED = "FAILED"  # anything else; the error code says what


@dataclass(frozen=True)
class AuditEvent:
    """Who did what, and how it ended. Never holds a question, a file name or document text."""

    actor_id: UUID
    actor_roles: frozenset[Role]
    action: str
    resource_type: str
    resource_id: str | None
    outcome: AuditOutcome
    error_code: str | None
    correlation_id: str | None


@dataclass(frozen=True)
class DocumentUpload:
    # The name the browser sent. Show it, but never use it as a storage path.
    filename: str
    # Open file. Read it in pieces and stop at MAX_UPLOAD_MB.
    content: BinaryIO = field(repr=False)
    source_type: SourceType
    visibility: Visibility
    course_id: str | None
    source_version: int


@dataclass(frozen=True)
class DocumentStatus:
    document_id: str
    status: DocumentState
    version: int
    chunk_count: int


@dataclass(frozen=True)
class DocumentRef:
    """The facts about a document that every one of its chunks repeats."""

    document_id: str
    version: int
    source_name: str
    visibility: Visibility
    course_id: str | None


@dataclass(frozen=True)
class ExtractedSection:
    # Doesn't repeat the heading below. The chunker decides where the heading goes.
    text: str = field(repr=False)
    page: int | None = None
    # The nearest heading above the text.
    section: str | None = None


@dataclass(frozen=True)
class Chunk:
    """A piece of a document with its metadata (section 4.4 of the guide, without tenant_id)."""

    chunk_id: str
    document_id: str
    document_version: int
    ordinal: int
    source_name: str
    page: int | None
    section: str | None
    visibility: Visibility
    course_id: str | None
    # An estimate that is meant to be a little too high, so that a prompt never gets too long.
    token_count: int
    content_hash: str
    text: str = field(repr=False)
    # Unknown while chunking. VectorStore fills it in on chunks it returns.
    embedding_model: str | None = None


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: Chunk
    # Higher is more similar.
    score: float


@dataclass(frozen=True)
class AccessFilter:
    """What a user may see. It only ever adds access, so AccessFilter() matches nothing.

    M3 must turn this into conditions inside the search query, with the same meaning as allows().
    """

    general: bool = False
    trainer: bool = False
    all_courses: bool = False
    course_ids: frozenset[str] = frozenset()
    # Set when the question is about one course: leaves out documents of other courses.
    only_course_id: str | None = None

    def allows(self, visibility: Visibility, course_id: str | None) -> bool:
        if self.only_course_id is not None and course_id not in (None, self.only_course_id):
            return False
        if visibility is Visibility.GENERAL:
            return self.general
        if visibility is Visibility.COURSE:
            return course_id is not None and (self.all_courses or course_id in self.course_ids)
        if visibility is Visibility.TRAINER:
            return self.trainer
        return False


@dataclass(frozen=True)
class Citation:
    document: str
    chunk_id: str
    page: int | None = None
    section: str | None = None


@dataclass(frozen=True)
class RagAnswer:
    answer: str = field(repr=False)
    sources: tuple[Citation, ...]
    grounded: bool
    session_id: str


@dataclass(frozen=True)
class ConversationTurn:
    question: str = field(repr=False)
    answer: str = field(repr=False)


@dataclass(frozen=True)
class Conversation:
    session_id: str
    user_id: UUID
    # Oldest first, already cut to the history limit.
    turns: tuple[ConversationTurn, ...] = ()
