"""The only place that chooses between a stub and the real implementation of each interface.

To plug in your module, find your `_build_...` function below and return your class when the
setting is `real`. Step by step: docs/DEVELOPMENT.md, "Replace your stub".
"""

import logging
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Impl, Settings, StartupError
from app.core.database import Database
from app.core.telemetry import instrument_components
from app.domain.interfaces import (
    Chunker,
    ConversationStore,
    EmbeddingProvider,
    IngestionService,
    P3Client,
    PolicyService,
    RagService,
    Retriever,
    TextExtractor,
    VectorStore,
)
from app.services.chunking import RecursiveChunker
from app.services.embeddings import OllamaEmbeddingProvider
from app.stubs.embedding import StubChunker, StubEmbeddingProvider
from app.stubs.ingestion import StubIngestionService, StubTextExtractor
from app.stubs.p3 import StubP3Client
from app.stubs.rag import StubConversationStore, StubRagService
from app.stubs.retrieval import StubPolicyService, StubRetriever, StubVectorStore

logger = logging.getLogger(__name__)

# Setting -> owning module. INGESTION_IMPL covers both of M1's interfaces.
IMPL_SETTINGS = {
    "INGESTION_IMPL": "M1",
    "CHUNKING_IMPL": "M2",
    "EMBEDDING_IMPL": "M2",
    "VECTOR_STORE_IMPL": "M3",
    "RETRIEVAL_IMPL": "M3",
    "POLICY_IMPL": "M3",
    "RAG_IMPL": "M4",
    "CONVERSATION_IMPL": "M4",
    "P3_CLIENT_IMPL": "M6",
}


@dataclass(frozen=True)
class Components:
    """One object per interface, shared by all requests, so they must be thread-safe."""

    ingestion: IngestionService
    extractor: TextExtractor
    chunker: Chunker
    embeddings: EmbeddingProvider
    vector_store: VectorStore
    policy: PolicyService
    retriever: Retriever
    rag: RagService
    conversations: ConversationStore
    p3: P3Client


def _not_implemented(setting: str) -> StartupError:
    owner = IMPL_SETTINGS[setting]
    return StartupError(
        f"{setting}=real, but {owner} has not added a real implementation to app/dependencies.py. "
        f"Set {setting}=stub, or ask the owner of {owner}."
    )


# --- M1 ---------------------------------------------------------------------------------------


def _build_ingestion(settings: Settings, database: Database) -> IngestionService:
    if settings.ingestion_impl is Impl.REAL:
        from app.services.ingestion import IngestionService as RealIngestionService

        return RealIngestionService(settings, database)
    return StubIngestionService()


def _build_extractor(settings: Settings) -> TextExtractor:
    if settings.ingestion_impl is Impl.REAL:
        from app.services.extraction import TextExtractor as RealTextExtractor

        return RealTextExtractor(settings.max_pdf_pages, settings.extraction_timeout_seconds)
    return StubTextExtractor()


# --- M2 ---------------------------------------------------------------------------------------


def _build_chunker(settings: Settings) -> Chunker:
    if settings.chunking_impl is Impl.REAL:
        return RecursiveChunker(settings.chunk_size, settings.chunk_overlap)
    return StubChunker()


def _build_embeddings(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_impl is Impl.REAL:
        return OllamaEmbeddingProvider(settings)
    return StubEmbeddingProvider()


# --- M3 ---------------------------------------------------------------------------------------


def _build_vector_store(settings: Settings, database: Database) -> VectorStore:
    if settings.vector_store_impl is Impl.REAL:
        raise _not_implemented("VECTOR_STORE_IMPL")
    return StubVectorStore()


def _build_policy(settings: Settings, p3: P3Client) -> PolicyService:
    if settings.policy_impl is Impl.REAL:
        raise _not_implemented("POLICY_IMPL")
    return StubPolicyService(p3)


def _build_retriever(
    settings: Settings,
    policy: PolicyService,
    embeddings: EmbeddingProvider,
    vector_store: VectorStore,
) -> Retriever:
    if settings.retrieval_impl is Impl.REAL:
        raise _not_implemented("RETRIEVAL_IMPL")
    return StubRetriever(policy)


# --- M4 ---------------------------------------------------------------------------------------


def _build_conversations(settings: Settings, database: Database) -> ConversationStore:
    if settings.conversation_impl is Impl.REAL:
        raise _not_implemented("CONVERSATION_IMPL")
    return StubConversationStore()


def _build_rag(
    settings: Settings, retriever: Retriever, conversations: ConversationStore
) -> RagService:
    if settings.rag_impl is Impl.REAL:
        raise _not_implemented("RAG_IMPL")
    return StubRagService(retriever, conversations, settings.top_k)


# --- M6 ---------------------------------------------------------------------------------------


def _build_p3_client(settings: Settings) -> P3Client:
    if settings.p3_client_impl is Impl.REAL:
        raise _not_implemented("P3_CLIENT_IMPL")
    return StubP3Client()


# --- Wiring -----------------------------------------------------------------------------------


def active_stubs(settings: Settings) -> list[str]:
    return [name for name in IMPL_SETTINGS if getattr(settings, name.lower()) is Impl.STUB]


def _check_stubs(settings: Settings) -> None:
    """Stubs return made-up data, so they are always announced and never run in production."""
    stubs = active_stubs(settings)
    if not stubs:
        return
    names = ", ".join(f"{name} ({IMPL_SETTINGS[name]})" for name in stubs)
    if not settings.stubs_allowed:
        raise StartupError(f"Stubs are not allowed when APP_ENV={settings.app_env}: {names}")
    logger.warning("Active stubs, returning sample data: %s", names)


def build_components(
    settings: Settings, database: Database, p3: P3Client | None = None
) -> Components:
    """The caller closes the database.

    Scripts and the evaluation may pass their own p3, for example with a fixed list of courses.
    """
    _check_stubs(settings)
    p3 = _build_p3_client(settings) if p3 is None else p3
    policy = _build_policy(settings, p3)
    embeddings = _build_embeddings(settings)
    vector_store = _build_vector_store(settings, database)
    retriever = _build_retriever(settings, policy, embeddings, vector_store)
    conversations = _build_conversations(settings, database)
    components = Components(
        ingestion=_build_ingestion(settings, database),
        extractor=_build_extractor(settings),
        chunker=_build_chunker(settings),
        embeddings=embeddings,
        vector_store=vector_store,
        policy=policy,
        retriever=retriever,
        rag=_build_rag(settings, retriever, conversations),
        conversations=conversations,
        p3=p3,
    )
    return instrument_components(components)


# --- What the routes ask for. Tests replace these through app.dependency_overrides. -------------


def get_components(request: Request) -> Components:
    components: Components = request.app.state.components
    return components


def get_rag_service(components: Annotated[Components, Depends(get_components)]) -> RagService:
    return components.rag


def get_ingestion_service(
    components: Annotated[Components, Depends(get_components)],
) -> IngestionService:
    return components.ingestion
