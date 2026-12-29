"""Turns text into vectors with the configured embedding model."""

import logging
import math

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.integrations.ollama import build_embeddings

# The timeout counts for each request, so a long document goes in groups.
BATCH_SIZE = 32

logger = logging.getLogger(__name__)


class OllamaEmbeddingProvider:
    """Never retries: the ingestion worker (M1) does that for a whole job."""

    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.model_version = settings.embedding_model_version
        self.dimension = settings.embedding_dimension
        self._embeddings = build_embeddings(settings)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors += self._embeddings.embed_documents(texts[start : start + BATCH_SIZE])
        for vector in vectors:
            self._check(vector)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vector = self._embeddings.embed_query(text)
        self._check(vector)
        return vector

    def _check(self, vector: list[float]) -> None:
        """Such a vector has no direction, so its similarity to a question would be meaningless."""
        if not any(vector) or not all(map(math.isfinite, vector)):
            logger.error("%s returned a vector that is all zeros or not finite", self.model)
            raise ServiceUnavailableError()
