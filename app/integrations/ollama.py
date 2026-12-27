"""The connection to Ollama, for M2 (embeddings) and M4 (chat model).

Both factories only create a client; nothing connects until the first call. Create the objects once
and share them: they are thread-safe. When Ollama fails, they raise ServiceUnavailableError (503)
and log what is wrong and what to do.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_ollama import ChatOllama, OllamaEmbeddings
from ollama import ResponseError

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError

CONNECT_TIMEOUT_SECONDS = 3
# nomic-embed-text was trained with these. Neither Ollama nor LangChain adds them.
NOMIC_DOCUMENT_PREFIX = "search_document: "
NOMIC_QUERY_PREFIX = "search_query: "

logger = logging.getLogger(__name__)


def build_chat_model(settings: Settings) -> BaseChatModel:
    """The language model for M4. Use the synchronous methods, such as invoke()."""
    return _Chat(
        model=settings.llm_model,
        base_url=settings.ollama_base_url,
        num_ctx=settings.llm_context_tokens,
        num_predict=settings.llm_max_output_tokens,
        temperature=settings.llm_temperature,
        keep_alive=settings.ollama_keep_alive_seconds,
        sync_client_kwargs=_client_options(settings),
    )


def build_embeddings(settings: Settings) -> Embeddings:
    """Embeddings for M2. Pass plain text: the prefixes the model needs are added here."""
    return _Embeddings(settings)


def _client_options(settings: Settings) -> dict[str, Any]:
    timeout = httpx.Timeout(settings.llm_timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
    return {"timeout": timeout}


@contextmanager
def _translated_errors(model: str) -> Iterator[None]:
    """Never logs Ollama's own error text, because it may repeat the prompt."""
    try:
        yield
    except (ConnectionError, httpx.ConnectError, httpx.ConnectTimeout) as exc:
        logger.error(
            "Ollama can't be reached. Start Ollama and check OLLAMA_BASE_URL, "
            "then run scripts/ollama_check.py"
        )
        raise ServiceUnavailableError() from exc
    except httpx.TimeoutException as exc:
        logger.error(
            "Ollama did not finish within LLM_TIMEOUT_SECONDS (model %s). "
            "Measure its speed with scripts/ollama_check.py",
            model,
        )
        raise ServiceUnavailableError() from exc
    except ResponseError as exc:
        if exc.status_code == 404:
            logger.error("Ollama doesn't have the model %s. Run: ollama pull %s", model, model)
        else:
            logger.error(
                "Ollama failed with status %s (model %s). See Ollama's own log",
                exc.status_code,
                model,
            )
        raise ServiceUnavailableError() from exc
    except (httpx.HTTPError, ValueError) as exc:
        logger.error(
            "Ollama sent no usable answer (%s, model %s). Check OLLAMA_BASE_URL",
            type(exc).__name__,
            model,
        )
        raise ServiceUnavailableError() from exc


class _Chat(ChatOllama):
    def _iterate_over_stream(
        self, messages: list[BaseMessage], stop: list[str] | None = None, **kwargs: Any
    ) -> Iterator[ChatGenerationChunk]:
        # Ask for the answer in one piece. ChatOllama always streams, and then the timeout would
        # apply to each piece, so a slow answer could take longer than the gateway waits.
        with _translated_errors(self.model):
            yield from super()._iterate_over_stream(messages, stop, **{**kwargs, "stream": False})


class _Embeddings(Embeddings):
    def __init__(self, settings: Settings) -> None:
        self._model = settings.embedding_model
        self._dimension = settings.embedding_dimension
        self._client = OllamaEmbeddings(
            model=settings.embedding_model,
            base_url=settings.ollama_base_url,
            keep_alive=settings.ollama_keep_alive_seconds,
            sync_client_kwargs=_client_options(settings),
        )
        is_nomic = settings.embedding_model.startswith("nomic-embed-text")
        self._document_prefix = NOMIC_DOCUMENT_PREFIX if is_nomic else ""
        self._query_prefix = NOMIC_QUERY_PREFIX if is_nomic else ""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, self._document_prefix)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], self._query_prefix)[0]

    def _embed(self, texts: list[str], prefix: str) -> list[list[float]]:
        if not texts:
            return []
        prefixed = [text if text.startswith(prefix) else prefix + text for text in texts]
        with _translated_errors(self._model):
            vectors = self._client.embed_documents(prefixed)
        if len(vectors) != len(texts):
            logger.error("Ollama returned %s vectors for %s texts", len(vectors), len(texts))
            raise ServiceUnavailableError()
        for vector in vectors:
            if len(vector) != self._dimension:
                logger.error(
                    "%s returns vectors of %s numbers, but EMBEDDING_DIMENSION=%s. "
                    "Correct EMBEDDING_MODEL or EMBEDDING_DIMENSION",
                    self._model,
                    len(vector),
                    self._dimension,
                )
                raise ServiceUnavailableError()
        return vectors
