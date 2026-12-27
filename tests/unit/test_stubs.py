from uuid import UUID

import pytest

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import ForbiddenError, NotFoundError
from app.dependencies import build_components
from app.domain.types import (
    AccessFilter,
    DocumentRef,
    ExtractedSection,
    Principal,
    RetrievedChunk,
    Role,
    SourceFormat,
    Visibility,
)
from app.stubs.embedding import StubChunker, StubEmbeddingProvider
from app.stubs.p3 import JAVA_COURSE_ID, PYTHON_COURSE_ID
from app.stubs.rag import NO_ANSWER, StubConversationStore, StubRagService
from app.stubs.retrieval import SAMPLE_CHUNKS, StubVectorStore
from tests.conftest import OTHER_USER_ID, USER_ID

EVERYTHING = AccessFilter(general=True, trainer=True, all_courses=True)


def user(*roles: Role, user_id: str = USER_ID) -> Principal:
    return Principal(UUID(user_id), frozenset(roles), access_token="x")


LEARNER = user(Role.LEARNER)


@pytest.mark.parametrize(
    ("access", "visible"),
    [
        (AccessFilter(), set()),
        (AccessFilter(only_course_id="A"), set()),
        (AccessFilter(general=True), {"general"}),
        (AccessFilter(general=True, course_ids=frozenset({"A"})), {"general", "course A"}),
        (EVERYTHING, {"general", "course A", "course B", "trainer", "trainer B"}),
        (
            AccessFilter(general=True, trainer=True, all_courses=True, only_course_id="A"),
            {"general", "course A", "trainer"},
        ),
    ],
)
def test_access_filter(access: AccessFilter, visible: set[str]) -> None:
    documents = {
        "general": (Visibility.GENERAL, None),
        "course A": (Visibility.COURSE, "A"),
        "course B": (Visibility.COURSE, "B"),
        "course without id": (Visibility.COURSE, None),
        "trainer": (Visibility.TRAINER, None),
        "trainer B": (Visibility.TRAINER, "B"),
    }
    assert {name for name, args in documents.items() if access.allows(*args)} == visible


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        ([Role.LEARNER], {"java-fundamentals-guide.pdf", "learning-policy.md"}),
        ([Role.TRAINER], {c.source_name for c in SAMPLE_CHUNKS}),
        ([Role.LEARNER, Role.ADMIN], {c.source_name for c in SAMPLE_CHUNKS}),
        ([], set()),
    ],
)
def test_retriever_respects_the_role(
    settings: Settings, offline_database: Database, roles: list[Role], expected: set[str]
) -> None:
    results = build_components(settings, offline_database).retriever.retrieve(
        "anything", user(*roles), None, 10
    )
    assert {result.chunk.source_name for result in results} == expected


def test_retriever_course_and_top_k(settings: Settings, offline_database: Database) -> None:
    retriever = build_components(settings, offline_database).retriever
    with pytest.raises(ForbiddenError):
        retriever.retrieve("q", LEARNER, PYTHON_COURSE_ID, 5)
    found = retriever.retrieve("q", user(Role.TRAINER), PYTHON_COURSE_ID, 5)
    assert {r.chunk.course_id for r in found} == {PYTHON_COURSE_ID, None}
    assert len(retriever.retrieve("q", user(Role.TRAINER), None, 2)) == 2


def test_vector_store() -> None:
    store = StubVectorStore()
    embeddings = StubEmbeddingProvider()
    chunks = list(SAMPLE_CHUNKS)
    vectors = embeddings.embed_documents([chunk.text for chunk in chunks])
    store.upsert(chunks, vectors, "m", "1")
    store.upsert(chunks, vectors, "m", "1")

    results = store.search(vectors[0], EVERYTHING, 10)
    assert len(results) == len(chunks)
    assert results[0].chunk.chunk_id == chunks[0].chunk_id
    assert results[0].chunk.embedding_model == "m"
    assert store.search(vectors[0], AccessFilter(), 10) == []

    trainer_vector = vectors[-1]
    learner = AccessFilter(general=True, course_ids=frozenset({JAVA_COURSE_ID}))
    seen = {r.chunk.visibility for r in store.search(trainer_vector, learner, 10)}
    assert Visibility.TRAINER not in seen

    store.delete_document(chunks[0].document_id, version=2)
    assert len(store.search(vectors[0], EVERYTHING, 10)) == len(chunks)
    store.delete_document(chunks[0].document_id)
    assert len(store.search(vectors[0], EVERYTHING, 10)) == len(chunks) - 1
    with pytest.raises(ValueError, match="argument"):
        store.upsert(chunks, vectors[:1], "m", "1")


def test_upsert_replaces_a_whole_version() -> None:
    store = StubVectorStore()
    embeddings = StubEmbeddingProvider()

    def save(version: int, *texts: str) -> None:
        sections = [ExtractedSection(text) for text in texts]
        document = DocumentRef("doc-1", version, "a.md", Visibility.GENERAL, None)
        chunks = StubChunker().chunk(document, sections)
        store.upsert(chunks, embeddings.embed_documents(list(texts)), "m", "1")

    def stored() -> set[str]:
        found = store.search(embeddings.embed_query("a"), EVERYTHING, 10)
        return {result.chunk.text for result in found}

    save(1, "a", "b", "c")
    save(2, "d")
    save(1, "e")
    assert stored() == {"d", "e"}
    store.upsert([], [], "m", "1")
    assert stored() == {"d", "e"}


class FixedRetriever:
    def __init__(self, results: list[RetrievedChunk]) -> None:
        self.results = results

    def retrieve(
        self, question: str, principal: Principal, course_id: str | None, top_k: int
    ) -> list[RetrievedChunk]:
        return self.results


def test_rag_cites_only_what_it_received() -> None:
    received = RetrievedChunk(SAMPLE_CHUNKS[1], 0.5)
    rag = StubRagService(FixedRetriever([received]), StubConversationStore(), 5)
    answer = rag.answer("What is the policy?", LEARNER, None, None)
    assert answer.grounded
    assert [source.chunk_id for source in answer.sources] == [received.chunk.chunk_id]


@pytest.mark.parametrize(
    ("question", "results"),
    [
        ("What is the policy?", []),
        ("Please ABSTAIN here", [RetrievedChunk(SAMPLE_CHUNKS[1], 0.5)]),
    ],
)
def test_rag_abstains(question: str, results: list[RetrievedChunk]) -> None:
    rag = StubRagService(FixedRetriever(results), StubConversationStore(), 5)
    answer = rag.answer(question, LEARNER, None, None)
    assert (answer.answer, answer.grounded, answer.sources) == (NO_ANSWER, False, ())


def test_conversations_belong_to_one_user() -> None:
    store = StubConversationStore()
    other = user(Role.ADMIN, user_id=OTHER_USER_ID)
    mine = store.get_or_create(None, LEARNER).session_id
    store.append(mine, LEARNER, "q", "a")
    assert len(store.get_or_create(mine, LEARNER).turns) == 1

    theirs = store.get_or_create(mine, other)
    assert theirs.session_id != mine
    assert theirs.turns == ()
    with pytest.raises(NotFoundError):
        store.append(mine, other, "q", "a")


def test_extract_and_chunk(settings: Settings, offline_database: Database) -> None:
    sections = build_components(settings, offline_database).extractor.extract(b"", SourceFormat.PDF)
    document = DocumentRef("doc-1", 2, "a.pdf", Visibility.COURSE, JAVA_COURSE_ID)
    chunks = StubChunker().chunk(document, sections)
    assert [c.page for c in chunks] == [1, 2]
    assert chunks == StubChunker().chunk(document, sections)
    assert len({c.chunk_id for c in chunks}) == 2
    assert StubChunker().chunk(document, []) == []


def test_text_and_token_are_not_in_repr() -> None:
    section = ExtractedSection("private text")
    assert "private text" not in repr(section)
    assert "STUB" not in repr(SAMPLE_CHUNKS[0])
