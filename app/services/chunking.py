"""Splits extracted text into chunks that can be searched and cited."""

import hashlib
import math
from pathlib import PurePath

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.domain.types import Chunk, DocumentRef, ExtractedSection


class RecursiveChunker:
    """Each chunk starts with the document's title and the heading, each on its own line.

    Sizes are in characters, and those two lines count towards the chunk size.
    """

    def __init__(self, chunk_size: int, chunk_overlap: int) -> None:
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def chunk(self, document: DocumentRef, sections: list[ExtractedSection]) -> list[Chunk]:
        title = PurePath(document.source_name).stem.replace("-", " ")
        chunks: list[Chunk] = []
        # Splitting each section on its own keeps the page and heading of every chunk right.
        for section in sections:
            prefix = self._line(title) + self._line(section.section or "")
            for piece in self._split(section.text, self._chunk_size - len(prefix)):
                chunks.append(_new_chunk(document, section, len(chunks), prefix + piece))
        return chunks

    def _line(self, text: str) -> str:
        """At most a quarter of the chunk, so that half of it is always left for the text."""
        text = " ".join(text.split())
        limit = self._chunk_size // 4 - 1  # 1 for the line break
        if not text or limit < 1:
            return ""
        if len(text) > limit:
            text = text[: limit - 1].rstrip() + "…"
        return text + "\n"

    def _split(self, text: str, size: int) -> list[str]:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=size,
            # A long title and heading leave less room. More overlap than half would mostly repeat.
            chunk_overlap=min(self._chunk_overlap, size // 2),
        )
        return [piece for piece in splitter.split_text(text) if piece.strip()]


def _new_chunk(document: DocumentRef, section: ExtractedSection, ordinal: int, text: str) -> Chunk:
    return Chunk(
        chunk_id=f"{document.document_id}-v{document.version}-c{ordinal:04d}",
        document_id=document.document_id,
        document_version=document.version,
        ordinal=ordinal,
        source_name=document.source_name,
        page=section.page,
        section=section.section,
        visibility=document.visibility,
        course_id=document.course_id,
        # Real text has about four characters per token, so this is a little too high on purpose.
        token_count=math.ceil(len(text) / 3),
        content_hash=f"sha256:{hashlib.sha256(text.encode()).hexdigest()}",
        text=text,
    )
