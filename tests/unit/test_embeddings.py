"""Embeddings with a fake model. One optional test uses the real Ollama."""

import math

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.domain.types import DocumentRef, ExtractedSection, Visibility
from app.services import embeddings as module
from app.services.chunking import RecursiveChunker
from app.services.embeddings import OllamaEmbeddingProvider


class FakeModel:
    """The vector of "text 7" is [7, 1], so that the order can be checked."""

    def __init__(self) -> None:
        self.batches: list[int] = []
        self.queries: list[str] = []
        self.bad: list[float] | None = None
        self.error: Exception | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if self.error:
            raise self.error
        self.batches.append(len(texts))
        vectors = [[float(text.split()[-1]), 1.0] for text in texts]
        return [*vectors[:-1], self.bad] if self.bad else vectors

    def embed_query(self, text: str) -> list[float]:
        if self.error:
            raise self.error
        self.queries.append(text)
        return self.bad or [0.5, 0.5]


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    fake = FakeModel()
    monkeypatch.setattr(module, "build_embeddings", lambda settings: fake)
    return fake


@pytest.fixture
def provider(model: FakeModel, settings: Settings) -> OllamaEmbeddingProvider:
    return OllamaEmbeddingProvider(settings)


def test_describes_the_model_from_the_settings(model: FakeModel, settings: Settings) -> None:
    changes = {
        "embedding_model": "other",
        "embedding_model_version": "v9",
        "embedding_dimension": 12,
    }
    provider = OllamaEmbeddingProvider(settings.model_copy(update=changes))
    assert (provider.model, provider.model_version, provider.dimension) == ("other", "v9", 12)


@pytest.mark.parametrize(
    ("count", "batches"), [(1, [1]), (32, [32]), (33, [32, 1]), (70, [32, 32, 6])]
)
def test_groups_of_32_in_the_same_order(
    provider: OllamaEmbeddingProvider, model: FakeModel, count: int, batches: list[int]
) -> None:
    vectors = provider.embed_documents([f"text {number}" for number in range(count)])
    assert [vector[0] for vector in vectors] == list(range(count))
    assert model.batches == batches


def test_no_texts_need_no_call(provider: OllamaEmbeddingProvider, model: FakeModel) -> None:
    assert provider.embed_documents([]) == []
    assert model.batches == []


def test_a_question_uses_embed_query(provider: OllamaEmbeddingProvider, model: FakeModel) -> None:
    assert provider.embed_query("How late?") == [0.5, 0.5]
    assert (model.queries, model.batches) == (["How late?"], [])


@pytest.mark.parametrize(
    "bad", [[0.0, 0.0], [math.nan, 1.0], [math.inf, 1.0], [1.0, -math.inf]], ids=str
)
def test_unusable_vectors_are_refused(
    provider: OllamaEmbeddingProvider,
    model: FakeModel,
    caplog: pytest.LogCaptureFixture,
    bad: list[float],
) -> None:
    model.bad = bad
    with pytest.raises(ServiceUnavailableError):
        provider.embed_documents(["secret 1", "secret 2"])
    with pytest.raises(ServiceUnavailableError):
        provider.embed_query("secret question")
    assert len(caplog.records) == 2
    assert "secret" not in caplog.text


def test_errors_pass_through_without_a_retry(
    provider: OllamaEmbeddingProvider, model: FakeModel
) -> None:
    model.error = ServiceUnavailableError()
    with pytest.raises(ServiceUnavailableError) as documents:
        provider.embed_documents(["text 1"])
    with pytest.raises(ServiceUnavailableError) as query:
        provider.embed_query("text 1")
    assert documents.value is query.value is model.error


def test_real_ollama_finds_the_late_submission_text(settings: Settings) -> None:
    """Skipped in CI and on machines without Ollama."""
    try:
        tags = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1).json()
        names = {model["name"] for model in tags["models"]}
    except (httpx.HTTPError, ValueError, KeyError):
        pytest.skip("Ollama is not running")
    if "nomic-embed-text:latest" not in names:
        pytest.skip("nomic-embed-text is not pulled")
    document = DocumentRef("doc-1", 1, "learning-policy.md", Visibility.GENERAL, None)
    sections = [
        ExtractedSection(
            "Work can be handed in up to three days late with a 10% deduction.",
            section="Late submissions",
        ),
        ExtractedSection(
            "A certificate is issued when every module is complete.", section="Certificates"
        ),
    ]
    chunks = RecursiveChunker(settings.chunk_size, settings.chunk_overlap).chunk(document, sections)
    provider = OllamaEmbeddingProvider(settings)
    late, certificates = provider.embed_documents([chunk.text for chunk in chunks])
    question = provider.embed_query("How late can I hand in my work?")
    assert len(question) == provider.dimension
    assert math.sumprod(question, late) > math.sumprod(question, certificates)
