"""The Ollama connection, against a fake HTTP server. One optional test uses the real Ollama."""

import json
import logging
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.dependencies import get_rag_service
from app.integrations.ollama import build_chat_model, build_embeddings

NOBODY_LISTENS = "http://127.0.0.1:1"


class FakeOllama:
    """Answers /api/chat and /api/embed, and remembers what it was asked."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.status = 200
        self.error = "model 'x' not found"
        self.dimension = 768
        self.vectors_missing = 0
        self.raw: bytes | None = None
        self.hang = False
        self.release = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(body)
                if fake.hang:
                    fake.release.wait(10)
                    return
                content = fake.raw or json.dumps(fake.answer(self.path, body)).encode()
                self.send_response(fake.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def answer(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if self.status != 200:
            return {"error": self.error}
        if path == "/api/embed":
            count = len(body["input"]) - self.vectors_missing
            return {"model": body["model"], "embeddings": [[0.5] * self.dimension] * count}
        return {
            "model": body["model"],
            "message": {"role": "assistant", "content": "Seventy percent."},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 12,
            "eval_count": 3,
            "eval_duration": 1_000_000,
        }

    def close(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ollama() -> Iterator[FakeOllama]:
    fake = FakeOllama()
    yield fake
    fake.close()


@pytest.fixture
def connected(settings: Settings, ollama: FakeOllama) -> Settings:
    return settings.model_copy(update={"ollama_base_url": ollama.url})


Call = Callable[[Settings], object]


def chat(settings: Settings) -> object:
    return build_chat_model(settings).invoke("my private question")


def embed(settings: Settings) -> object:
    return build_embeddings(settings).embed_query("my private question")


BOTH = pytest.mark.parametrize(
    ("call", "model"), [(chat, "llama3.2:3b"), (embed, "nomic-embed-text")]
)


def test_chat_sends_the_settings(connected: Settings, ollama: FakeOllama) -> None:
    answer = build_chat_model(connected).invoke("What is the pass mark?")
    assert answer.text == "Seventy percent."
    assert answer.usage_metadata is not None
    assert answer.usage_metadata["output_tokens"] == 3
    [request] = ollama.requests
    assert request["model"] == "llama3.2:3b"
    assert request["options"] == {"num_ctx": 4096, "num_predict": 400, "temperature": 0.0}
    assert request["keep_alive"] == 1800
    # A streamed answer would make the timeout count per piece instead of for the whole answer.
    assert request["stream"] is False


def test_chat_also_works_with_stream(connected: Settings) -> None:
    pieces = build_chat_model(connected).stream("What is the pass mark?")
    assert "".join(piece.text for piece in pieces) == "Seventy percent."


def test_embeddings_add_the_prefixes(connected: Settings, ollama: FakeOllama) -> None:
    embeddings = build_embeddings(connected)
    assert len(embeddings.embed_query("late work")) == 768
    assert len(embeddings.embed_documents(["one", "two"])) == 2
    assert [request["input"] for request in ollama.requests] == [
        ["search_query: late work"],
        ["search_document: one", "search_document: two"],
    ]
    assert ollama.requests[0]["keep_alive"] == 1800


def test_prefixes_are_never_added_twice(connected: Settings, ollama: FakeOllama) -> None:
    embeddings = build_embeddings(connected)
    embeddings.embed_query("search_query: late work")
    embeddings.embed_documents(["search_document: one"])
    assert [request["input"] for request in ollama.requests] == [
        ["search_query: late work"],
        ["search_document: one"],
    ]


def test_other_models_get_no_prefix(connected: Settings, ollama: FakeOllama) -> None:
    other = connected.model_copy(update={"embedding_model": "mxbai-embed-large"})
    build_embeddings(other).embed_query("late work")
    assert ollama.requests[0]["input"] == ["late work"]


def test_no_texts_need_no_call(settings: Settings) -> None:
    offline = settings.model_copy(update={"ollama_base_url": NOBODY_LISTENS})
    assert build_embeddings(offline).embed_documents([]) == []


@BOTH
def test_unreachable(
    settings: Settings, caplog: pytest.LogCaptureFixture, call: Call, model: str
) -> None:
    with pytest.raises(ServiceUnavailableError) as caught:
        call(settings.model_copy(update={"ollama_base_url": NOBODY_LISTENS}))
    assert "127.0.0.1" not in caught.value.message
    assert "can't be reached" in caplog.text
    assert "OLLAMA_BASE_URL" in caplog.text


@BOTH
def test_missing_model(
    connected: Settings,
    ollama: FakeOllama,
    caplog: pytest.LogCaptureFixture,
    call: Call,
    model: str,
) -> None:
    ollama.status = 404
    with pytest.raises(ServiceUnavailableError):
        call(connected)
    assert f"ollama pull {model}" in caplog.text


@BOTH
def test_timeout(
    connected: Settings,
    ollama: FakeOllama,
    caplog: pytest.LogCaptureFixture,
    call: Call,
    model: str,
) -> None:
    ollama.hang = True
    with pytest.raises(ServiceUnavailableError):
        call(connected.model_copy(update={"llm_timeout_seconds": 0.1}))
    assert "LLM_TIMEOUT_SECONDS" in caplog.text


@BOTH
def test_other_failures(
    connected: Settings,
    ollama: FakeOllama,
    caplog: pytest.LogCaptureFixture,
    call: Call,
    model: str,
) -> None:
    ollama.status = 500
    ollama.error = "failed on: my private question"
    with pytest.raises(ServiceUnavailableError):
        call(connected)
    assert "500" in caplog.text
    assert "private" not in caplog.text


@BOTH
def test_an_answer_that_is_not_from_ollama(
    connected: Settings, ollama: FakeOllama, call: Call, model: str
) -> None:
    ollama.raw = b"<html>some other server</html>"
    with pytest.raises(ServiceUnavailableError):
        call(connected)


def test_wrong_dimension(
    connected: Settings, ollama: FakeOllama, caplog: pytest.LogCaptureFixture
) -> None:
    ollama.dimension = 384
    with pytest.raises(ServiceUnavailableError):
        embed(connected)
    assert "384" in caplog.text
    assert "EMBEDDING_DIMENSION=768" in caplog.text


def test_missing_vectors(connected: Settings, ollama: FakeOllama) -> None:
    ollama.vectors_missing = 1
    with pytest.raises(ServiceUnavailableError):
        build_embeddings(connected).embed_documents(["one", "two"])


def test_api_answers_503_without_the_internal_url(
    app: FastAPI,
    client: TestClient,
    settings: Settings,
    auth: Callable[..., dict[str, str]],
) -> None:
    class UsesOllama:
        def answer(self, question: str, *_: object) -> None:
            build_chat_model(
                settings.model_copy(update={"ollama_base_url": NOBODY_LISTENS})
            ).invoke(question)

    app.dependency_overrides[get_rag_service] = UsesOllama
    response = client.post(
        "/api/v1/ask", json={"question": "my private question"}, headers=auth("LEARNER")
    )
    assert (response.status_code, response.json()["code"]) == (503, "SERVICE_UNAVAILABLE")
    assert response.json()["path"] == "/api/v1/ask"
    assert response.json()["traceId"]
    for hidden in ("127.0.0.1", "11434", "llama", "private"):
        assert hidden not in response.text.lower()


def test_real_ollama(settings: Settings) -> None:
    """Skipped in CI and on machines without Ollama."""
    try:
        tags = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1).json()
        names = {model["name"] for model in tags["models"]}
    except (httpx.HTTPError, ValueError, KeyError):
        pytest.skip("Ollama is not running")
    if "nomic-embed-text:latest" not in names:
        pytest.skip("nomic-embed-text is not pulled")
    embeddings = build_embeddings(settings)
    question = embeddings.embed_query("How late can I hand in my work?")
    near, far = embeddings.embed_documents(
        ["Work can be handed in up to three days late.", "Weeks 5-7 cover Spring Boot."]
    )

    def similarity(other: list[float]) -> float:
        return sum(a * b for a, b in zip(question, other, strict=True))

    assert similarity(near) > similarity(far)


def test_log_level_of_the_failures(settings: Settings, caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(ServiceUnavailableError):
        embed(settings.model_copy(update={"ollama_base_url": NOBODY_LISTENS}))
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
