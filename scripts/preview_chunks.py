"""Show how documents are split into chunks.

    python -m scripts.preview_chunks sample_docs/learning-policy.md
    python -m scripts.preview_chunks --compare

Without a file it takes all sample documents. --compare shows three settings in one table. It reads
files with M1's extractor when INGESTION_IMPL=real, and otherwise with a simple one of its own.
"""

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.config import Impl, Settings, load_settings
from app.core.database import Database
from app.core.errors import AppError
from app.dependencies import build_components
from app.domain.types import Chunk, DocumentRef, ExtractedSection, SourceFormat, Visibility
from app.services.chunking import RecursiveChunker
from scripts.sample_docs import read_manifest

COMPARED = ((500, 75), (900, 150), (1400, 200))
PREVIEW_CHARACTERS = 70
FORMATS = {
    ".pdf": SourceFormat.PDF,
    ".md": SourceFormat.MARKDOWN,
    ".txt": SourceFormat.TEXT,
    ".html": SourceFormat.HTML,
}


def read_sections(path: Path) -> list[ExtractedSection]:
    """A simple stand-in for M1's extractor, good enough to look at chunks."""
    source_format = FORMATS[path.suffix.lower()]
    if source_format is SourceFormat.PDF:
        pages = [page.extract_text() for page in PdfReader(path).pages]
        return [ExtractedSection(text, page=n) for n, text in enumerate(pages, 1) if text.strip()]
    text = path.read_text(encoding="utf-8")
    if source_format is SourceFormat.HTML:
        text = _html_to_markdown(text)
    if source_format is SourceFormat.TEXT:
        return [ExtractedSection(text)] if text.strip() else []
    return _split_at_headings(text)


def _html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["head", "script", "style", "nav", "footer"]):
        tag.decompose()
    for heading in soup(re.compile(r"^h[1-6]$")):
        heading.replace_with(f"\n# {' '.join(heading.get_text().split())}\n")
    return soup.get_text(" ")


def _split_at_headings(markdown: str) -> list[ExtractedSection]:
    found: list[tuple[str | None, list[str]]] = [(None, [])]
    in_code = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        heading = None if in_code else re.match(r"#{1,6}\s+(.+)", line)
        if heading:
            found.append((heading[1].strip(), []))
        else:
            found[-1][1].append(line)
    sections = [ExtractedSection("\n".join(lines).strip(), section=name) for name, lines in found]
    return [section for section in sections if section.text]


def extract(paths: list[Path], settings: Settings) -> list[list[ExtractedSection]]:
    if settings.ingestion_impl is Impl.STUB:
        return [read_sections(path) for path in paths]
    database = Database(settings)
    try:
        extractor = build_components(settings, database).extractor
        return [extractor.extract(p.read_bytes(), FORMATS[p.suffix.lower()]) for p in paths]
    finally:
        database.close()


def split(
    path: Path, sections: list[ExtractedSection], chunk_size: int, chunk_overlap: int
) -> list[Chunk]:
    document = DocumentRef(path.stem, 1, path.name, Visibility.GENERAL, None)
    return RecursiveChunker(chunk_size, chunk_overlap).chunk(document, sections)


def summary(chunks: list[Chunk]) -> tuple[int, int, int, int]:
    """Number of chunks, and the shortest, average and longest in characters."""
    lengths = [len(chunk.text) for chunk in chunks] or [0]
    return len(chunks), min(lengths), round(sum(lengths) / len(lengths)), max(lengths)


def show_document(path: Path, chunks: list[Chunk]) -> None:
    count, shortest, average, longest = summary(chunks)
    print(f"\n{path.name}")
    if not chunks:
        print("No text found.")
        return
    print(f"{count} chunks: shortest {shortest}, average {average}, longest {longest} characters")
    for chunk in chunks:
        page = f"page {chunk.page}" if chunk.page else "no page"
        start = " | ".join(chunk.text.splitlines())[:PREVIEW_CHARACTERS]
        print(f"  {chunk.chunk_id}  {page}  {len(chunk.text):>5}  {start}")


def show_comparison(documents: list[tuple[Path, list[ExtractedSection]]]) -> None:
    print(f"{len(documents)} documents, lengths in characters\n")
    print("| Size/overlap | Chunks | Shortest | Average | Longest |")
    print("|---|---|---|---|---|")
    for size, overlap in COMPARED:
        chunks = [c for path, sections in documents for c in split(path, sections, size, overlap)]
        print(f"| {size}/{overlap} | " + " | ".join(map(str, summary(chunks))) + " |")


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show how documents are split into chunks.")
    parser.add_argument("files", nargs="*", type=Path, help="default: all sample documents")
    parser.add_argument("--compare", action="store_true", help="compare three chunk settings")
    options = parser.parse_args(arguments)
    # An older Windows console can't print every character of a document.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    paths = options.files or [sample.path for sample in read_manifest()]
    for path in paths:
        if path.suffix.lower() not in FORMATS or not path.is_file():
            print(f"{path} is missing or is not PDF, Markdown, text or HTML", file=sys.stderr)
            return 1
    settings = load_settings()
    try:
        documents = list(zip(paths, extract(paths, settings), strict=True))
    except (AppError, PyPdfError, UnicodeDecodeError) as error:
        print(f"A file can't be read ({type(error).__name__})", file=sys.stderr)
        return 1
    if options.compare:
        show_comparison(documents)
    else:
        for path, sections in documents:
            chunks = split(path, sections, settings.chunk_size, settings.chunk_overlap)
            show_document(path, chunks)
    return 0


if __name__ == "__main__":
    sys.exit(main())
