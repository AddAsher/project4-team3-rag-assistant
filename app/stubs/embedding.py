"""M2 stubs: one chunk per section, and vectors made from a hash (repeatable, but meaningless)."""

import hashlib
import math

from app.domain.types import Chunk, DocumentRef, ExtractedSection


def estimate_tokens(text: str) -> int:
    """A little too high on purpose, as Chunk.token_count asks."""
    return math.ceil(len(text) / 3)


class StubChunker:
    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]:
        return [
            Chunk(
                chunk_id=f"{document.document_id}-v{document.version}-c{ordinal:04d}",
                document_id=document.document_id,
                document_version=document.version,
                ordinal=ordinal,
                source_name=document.source_name,
                page=section.page,
                section=section.section,
                visibility=document.visibility,
                course_id=document.course_id,
                token_count=estimate_tokens(section.text),
                content_hash=f"sha256:{hashlib.sha256(section.text.encode()).hexdigest()}",
                text=section.text,
            )
            for ordinal, section in enumerate(sections)
        ]


class StubEmbeddingProvider:
    model = "stub-embedding"
    model_version = "0"
    # The size of the embedding.vector column, so these also fit in the real vector store.
    dimension = 768

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        digest = hashlib.shake_256(text.encode()).digest(self.dimension)
        return [byte / 255 for byte in digest]
