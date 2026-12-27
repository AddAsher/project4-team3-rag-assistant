"""The contract of each module. A class matches a Protocol by having the same methods.

Agree with the team before changing anything here: other modules and the stubs rely on it.
All methods are synchronous. The errors named below are in app/core/errors.py. Any method that
needs the database, P3 or a model provider raises ServiceUnavailableError when that is down.
"""

from typing import Protocol

from app.domain.types import (
    AccessFilter,
    AuditEvent,
    Chunk,
    Conversation,
    DocumentRef,
    DocumentStatus,
    DocumentUpload,
    ExtractedSection,
    Principal,
    RagAnswer,
    RetrievedChunk,
    SourceFormat,
)


class AuditLog(Protocol):
    """Owner: M5. A permanent record of document administration and refused requests.

    The API writes these events itself, so other modules don't need to call this.
    """

    def record(self, events: list[AuditEvent]) -> None:
        """Save the events in their own transaction. Never raises: a failure is only logged."""
        ...


class IngestionService(Protocol):
    """Owner: M1. Accepts documents and reports on their processing.

    The API has already checked that the caller is an ADMIN.
    """

    def submit(self, upload: DocumentUpload, principal: Principal) -> DocumentStatus:
        """Validate and store the file, create the document and its job, and return at once.

        Raises FileTooLargeError above MAX_UPLOAD_MB and UnsupportedFileError when the content is
        not PDF, Markdown, text or HTML. Check the content itself, not only the extension.
        """
        ...

    def get_status(self, document_id: str, principal: Principal) -> DocumentStatus:
        """Raises NotFoundError for an unknown document."""
        ...

    def request_reindex(
        self, document_ids: list[str], principal: Principal
    ) -> list[DocumentStatus]:
        """Queue documents for new chunks and embeddings; statuses come back in the same order.

        Raises NotFoundError if any document is unknown, and then queues none of them.
        """
        ...


class TextExtractor(Protocol):
    """Owner: M1. Turns a file into text, keeping page and section for citations."""

    def extract(self, content: bytes, source_format: SourceFormat) -> list[ExtractedSection]:
        """Sections in reading order. Raises UnsupportedFileError if the file can't be read.

        `section` is the nearest heading, and `text` doesn't repeat it.
        """
        ...


class Chunker(Protocol):
    """Owner: M2. Splits text using CHUNK_SIZE and CHUNK_OVERLAP."""

    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]:
        """The same input must always give the same chunk ids. No text gives an empty list.

        `token_count` is an estimate that is meant to be a little too high.
        """
        ...


class EmbeddingProvider(Protocol):
    """Owner: M2. Turns text into vectors. Questions and documents must use the same model."""

    # Read-only, so that an implementation may use either attributes or properties.
    @property
    def model(self) -> str: ...
    @property
    def model_version(self) -> str: ...
    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, in the same order. May raise RateLimitedError."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """May raise RateLimitedError."""
        ...


class VectorStore(Protocol):
    """Owner: M3. Stores vectors and searches them, always within an access filter."""

    def upsert(
        self, chunks: list[Chunk], vectors: list[list[float]], model: str, model_version: str
    ) -> None:
        """Replace everything stored for each document version in this call, in one transaction.

        One call carries all chunks of a version: chunks left out of it are gone afterwards. Writes
        the `chunk` and the `embedding` rows. The `document` row must already exist. Empty lists
        do nothing.

        Raises ValueError when the two lists have different lengths.
        """
        ...

    def search(self, vector: list[float], access: AccessFilter, top_k: int) -> list[RetrievedChunk]:
        """The most similar chunks, best first.

        Searches only the version with `is_active`, whatever its status: a document that is being
        reindexed stays searchable.

        The filter must be part of the query. Removing forbidden chunks afterwards is not enough:
        they would already have used up places in the top_k. An empty filter returns nothing.
        """
        ...

    def delete_document(self, document_id: str, version: int | None = None) -> None:
        """Remove one version, or all when version is None. An unknown document is not an error."""
        ...


class PolicyService(Protocol):
    """Owner: M3. Decides what a user may see (docs/ASSUMPTIONS.md, A-06)."""

    def access_filter_for(self, principal: Principal, course_id: str | None) -> AccessFilter:
        """Built only from the verified principal and P3's data. Unknown roles get nothing.

        course_id comes from the request. It may only narrow the result, never add access. Raises
        ForbiddenError when a learner names a course they aren't enrolled in, with the same
        answer when that course doesn't exist.
        """
        ...


class Retriever(Protocol):
    """Owner: M3. Finds the chunks that may help to answer a question."""

    def retrieve(
        self, question: str, principal: Principal, course_id: str | None, top_k: int
    ) -> list[RetrievedChunk]:
        """Get the access filter first, then search with it. Best first; may be empty.

        Raises ForbiddenError as PolicyService does.
        """
        ...


class RagService(Protocol):
    """Owner: M4. Answers a question from retrieved chunks only."""

    def answer(
        self, question: str, principal: Principal, session_id: str | None, course_id: str | None
    ) -> RagAnswer:
        """Every source must be a chunk that was retrieved for this question.

        Without enough evidence, return a no-answer text with grounded=False and no sources.
        Decide grounded in code; never take it from the model. Raises ForbiddenError as Retriever
        does, and may raise RateLimitedError.
        """
        ...


class ConversationStore(Protocol):
    """Owner: M4. Short history per session. History is context, never evidence."""

    def get_or_create(self, session_id: str | None, principal: Principal) -> Conversation:
        """The user's conversation, or a new one with a new id.

        A session that is unknown, expired or owned by someone else gives a new conversation, so
        the caller can't find out which sessions exist.
        """
        ...

    def append(self, session_id: str, principal: Principal, question: str, answer: str) -> None:
        """Raises NotFoundError unless the session exists and belongs to this user."""
        ...


class P3Client(Protocol):
    """Owner: M6. Calls P3 with the user's own token (principal.access_token)."""

    def enrolled_course_ids(self, principal: Principal) -> set[str]:
        """The courses this user is enrolled in.

        Raises ServiceUnavailableError when P3 can't answer. Never return an empty set for that:
        it would look like a user without courses.
        """
        ...
