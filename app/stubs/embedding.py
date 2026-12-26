"""M2 stubs: one chunk per section, and vectors made from a hash (repeatable, but meaningless)."""

import hashlib

from app.domain.types import Chunk, DocumentRef, ExtractedSection


class StubChunker:
    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]:
        return [
            Chunk(
                chunk_id=f"{document.document_id}-v{document.version}-c{ordinal:03d}",
                document_id=document.document_id,
                document_version=document.version,
                ordinal=ordinal,
                source_name=document.source_name,
                page=section.page,
                section=section.section,
                visibility=document.visibility,
                course_id=document.course_id,
                token_count=len(section.text.split()),
                content_hash=f"sha256:{hashlib.sha256(section.text.encode()).hexdigest()}",
                text=section.text,
            )
            for ordinal, section in enumerate(sections)
        ]


class StubEmbeddingProvider:
    model = "stub-embedding"
    model_version = "0"
    dimension = 8

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [byte / 255 for byte in digest[: self.dimension]]
