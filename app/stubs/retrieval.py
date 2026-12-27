"""M3 stubs. The data is fake, but the access rules (A-06) are followed for real."""

import math
import threading
from dataclasses import replace
from pathlib import Path

from app.core.errors import ForbiddenError
from app.domain.interfaces import P3Client, PolicyService
from app.domain.types import (
    AccessFilter,
    Chunk,
    Principal,
    RetrievedChunk,
    Role,
    Visibility,
)
from app.stubs.embedding import estimate_tokens
from app.stubs.p3 import JAVA_COURSE_ID, PYTHON_COURSE_ID


def _sample(
    file_name: str,
    page: int | None,
    section: str,
    visibility: Visibility,
    course_id: str | None,
    text: str,
) -> Chunk:
    document_id = f"doc-stub-{Path(file_name).stem}"
    return Chunk(
        chunk_id=f"{document_id}-v1-c0000",
        document_id=document_id,
        document_version=1,
        ordinal=0,
        source_name=file_name,
        page=page,
        section=section,
        visibility=visibility,
        course_id=course_id,
        token_count=estimate_tokens(text),
        content_hash="sha256:stub",
        text=f"[STUB] {text}",
        embedding_model="stub-embedding",
    )


SAMPLE_CHUNKS = (
    _sample(
        "java-fundamentals-guide.pdf",
        1,
        "Prerequisites",
        Visibility.COURSE,
        JAVA_COURSE_ID,
        "No earlier Java experience is needed.",
    ),
    _sample(
        "learning-policy.md",
        None,
        "Attendance",
        Visibility.GENERAL,
        None,
        "Learners should attend at least 80% of live sessions.",
    ),
    _sample(
        "python-data-analysis-guide.html",
        None,
        "Prerequisites",
        Visibility.COURSE,
        PYTHON_COURSE_ID,
        "Learners need basic Python.",
    ),
    _sample(
        "trainer-handbook.md",
        None,
        "Grading",
        Visibility.TRAINER,
        None,
        "Trainers grade projects within five working days.",
    ),
)


class StubPolicyService:
    def __init__(self, p3: P3Client) -> None:
        self._p3 = p3

    def access_filter_for(self, principal: Principal, course_id: str | None) -> AccessFilter:
        if principal.roles & {Role.TRAINER, Role.ADMIN}:
            return AccessFilter(
                general=True, trainer=True, all_courses=True, only_course_id=course_id
            )
        if Role.LEARNER in principal.roles:
            enrolled = frozenset(self._p3.enrolled_course_ids(principal))
            if course_id is not None and course_id not in enrolled:
                raise ForbiddenError()
            return AccessFilter(general=True, course_ids=enrolled, only_course_id=course_id)
        return AccessFilter()


class StubRetriever:
    """Returns the same sample chunks for every question, minus the ones the user may not see."""

    def __init__(self, policy: PolicyService) -> None:
        self._policy = policy

    def retrieve(
        self, question: str, principal: Principal, course_id: str | None, top_k: int
    ) -> list[RetrievedChunk]:
        access = self._policy.access_filter_for(principal, course_id)
        allowed = [c for c in SAMPLE_CHUNKS if access.allows(c.visibility, c.course_id)]
        return [
            RetrievedChunk(chunk, score=round(0.9 - rank * 0.1, 2))
            for rank, chunk in enumerate(allowed[:top_k])
        ]


class StubVectorStore:
    """A small in-memory store. It starts empty and loses its data on restart.

    It doesn't know the document table, so it treats every stored version as active.
    """

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], tuple[Chunk, list[float]]] = {}
        self._lock = threading.Lock()

    def upsert(
        self, chunks: list[Chunk], vectors: list[list[float]], model: str, model_version: str
    ) -> None:
        rows = {
            (chunk.chunk_id, model, model_version): (replace(chunk, embedding_model=model), vector)
            for chunk, vector in zip(chunks, vectors, strict=True)
        }
        versions = {(chunk.document_id, chunk.document_version) for chunk in chunks}
        with self._lock:
            kept = {
                key: (chunk, vector)
                for key, (chunk, vector) in self._rows.items()
                if (chunk.document_id, chunk.document_version) not in versions
            }
            self._rows = kept | rows

    def search(self, vector: list[float], access: AccessFilter, top_k: int) -> list[RetrievedChunk]:
        with self._lock:
            rows = list(self._rows.values())
        found = [
            RetrievedChunk(chunk, _cosine(vector, stored))
            for chunk, stored in rows
            if access.allows(chunk.visibility, chunk.course_id)
        ]
        return sorted(found, key=lambda result: result.score, reverse=True)[:top_k]

    def delete_document(self, document_id: str, version: int | None = None) -> None:
        with self._lock:
            self._rows = {
                key: (chunk, vector)
                for key, (chunk, vector) in self._rows.items()
                if chunk.document_id != document_id
                or (version is not None and chunk.document_version != version)
            }


def _cosine(a: list[float], b: list[float]) -> float:
    length = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b, strict=True)) / length if length else 0.0
