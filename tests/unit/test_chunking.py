import hashlib
import math
from itertools import pairwise

import pytest

from app.core.config import Impl, Settings
from app.dependencies import _build_chunker
from app.domain.types import Chunk, DocumentRef, ExtractedSection, Visibility
from app.services.chunking import RecursiveChunker
from scripts.preview_chunks import read_sections
from scripts.sample_docs import read_manifest

DOCUMENT = DocumentRef("doc-1", 2, "learning-policy.md", Visibility.COURSE, "7")
LONG_TEXT = "\n\n".join(
    f"Paragraph {number} explains one rule of the course in a few plain words. " * 3
    for number in range(30)
)


def split(*sections: ExtractedSection, size: int = 900, overlap: int = 150) -> list[Chunk]:
    return RecursiveChunker(size, overlap).chunk(DOCUMENT, list(sections))


def body(chunk: Chunk, prefix_lines: int) -> str:
    return chunk.text.split("\n", prefix_lines)[prefix_lines]


def assert_all_text_is_found(text: str, bodies: list[str]) -> None:
    """Every piece is in the text, in order, and only white space lies between two pieces."""
    covered = 0
    start = -1
    for piece in bodies:
        start = text.find(piece, start + 1)
        assert start >= 0, "a chunk holds text that isn't in the section, or in another order"
        assert not text[covered:start].strip(), "text is missing between two chunks"
        covered = max(covered, start + len(piece))
    assert not text[covered:].strip(), "text is missing at the end"


def test_a_short_section_is_one_chunk_with_its_title_and_heading() -> None:
    [chunk] = split(ExtractedSection("The pass mark is 70%.", page=4, section="Assessment"))
    text = "learning policy\nAssessment\nThe pass mark is 70%."
    assert chunk == Chunk(
        chunk_id="doc-1-v2-c0000",
        document_id="doc-1",
        document_version=2,
        ordinal=0,
        source_name="learning-policy.md",
        page=4,
        section="Assessment",
        visibility=Visibility.COURSE,
        course_id="7",
        token_count=math.ceil(len(text) / 3),
        content_hash=f"sha256:{hashlib.sha256(text.encode()).hexdigest()}",
        text=text,
    )


def test_without_a_heading_only_the_title_is_added() -> None:
    [chunk] = split(ExtractedSection("Some text."))
    assert chunk.text == "learning policy\nSome text."
    assert (chunk.section, chunk.page) == (None, None)


def test_a_long_section_is_split_with_overlap_and_the_heading_in_every_chunk() -> None:
    chunks = split(ExtractedSection(LONG_TEXT, page=1, section="Rules"))
    assert len(chunks) > 5
    assert all(chunk.text.startswith("learning policy\nRules\n") for chunk in chunks)
    # The title and the heading count towards the size.
    assert max(len(chunk.text) for chunk in chunks) <= 900
    assert_all_text_is_found(LONG_TEXT, [body(chunk, 2) for chunk in chunks])


def test_neighbours_overlap() -> None:
    words = " ".join(f"word{number}" for number in range(500))
    bodies = [body(chunk, 1) for chunk in split(ExtractedSection(words))]
    for left, right in pairwise(bodies):
        first_word = right.split(" ", 1)[0]
        assert first_word in left.split(" ")
    assert_all_text_is_found(words, bodies)


def test_a_chunk_never_crosses_a_section_and_ordinals_continue() -> None:
    chunks = split(
        ExtractedSection(LONG_TEXT, page=1, section="Rules"),
        ExtractedSection("Short.", page=2, section="Rules"),
        ExtractedSection("Other.", page=2, section="Certificates"),
    )
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert [chunk.chunk_id for chunk in chunks] == [
        f"doc-1-v2-c{number:04d}" for number in range(len(chunks))
    ]
    assert [(chunk.page, chunk.section) for chunk in chunks[-3:]] == [
        (1, "Rules"),
        (2, "Rules"),
        (2, "Certificates"),
    ]
    assert body(chunks[-2], 2) == "Short."


def test_the_same_input_gives_the_same_chunks() -> None:
    section = ExtractedSection(LONG_TEXT, page=1, section="Rules")
    assert split(section) == split(section)


def test_empty_sections_are_skipped_without_a_gap_in_the_ordinals() -> None:
    chunks = split(
        ExtractedSection("", section="Empty"),
        ExtractedSection("One."),
        ExtractedSection(" \n\t\n ", section="Blank"),
        ExtractedSection("Two."),
    )
    assert [(chunk.ordinal, body(chunk, 1)) for chunk in chunks] == [(0, "One."), (1, "Two.")]


def test_no_sections_give_no_chunks() -> None:
    assert split() == []


def test_a_blank_heading_adds_no_line() -> None:
    [chunk] = split(ExtractedSection("Text.", section="  "))
    assert chunk.text == "learning policy\nText."


@pytest.mark.parametrize(
    "text",
    ["x" * 5000, "é👩‍💻ü" * 900, " ".join(f"Prüfung {n} bestanden 🎉" for n in range(300))],
    ids=["no spaces", "emoji without spaces", "accents and emoji"],
)
def test_difficult_text_is_complete_and_within_the_size(text: str) -> None:
    chunks = split(ExtractedSection(text, section="Übersicht 🚀"))
    assert max(len(chunk.text) for chunk in chunks) <= 900
    if " " in text:
        assert_all_text_is_found(text, [body(chunk, 2) for chunk in chunks])
    else:
        # A repeating text matches in many places, so rebuild it from the known overlap instead.
        bodies = [body(chunk, 2) for chunk in chunks]
        rebuilt = bodies[0] + "".join(piece[150:] for piece in bodies[1:])
        assert rebuilt == text


def test_a_very_long_heading_is_shortened_in_the_text_only() -> None:
    heading = "A heading that goes on\nand on " * 60
    chunks = split(ExtractedSection(LONG_TEXT, section=heading))
    assert max(len(chunk.text) for chunk in chunks) <= 900
    assert all(chunk.section == heading for chunk in chunks)
    second_line = chunks[0].text.split("\n")[1]
    assert second_line.startswith("A heading that goes on and on A heading")
    assert second_line.endswith("…")
    assert_all_text_is_found(LONG_TEXT, [body(chunk, 2) for chunk in chunks])


@pytest.mark.parametrize(("size", "overlap"), [(1, 0), (2, 1), (10, 9), (60, 59), (900, 899)])
def test_every_allowed_setting_works(size: int, overlap: int) -> None:
    chunks = split(
        ExtractedSection("Late work loses ten percent. " * 5, section="Late submissions"),
        size=size,
        overlap=overlap,
    )
    assert chunks
    assert max(len(chunk.text) for chunk in chunks) <= size


SAMPLES = [(sample.path.name, read_sections(sample.path)) for sample in read_manifest()]


@pytest.mark.parametrize(("name", "sections"), SAMPLES)
@pytest.mark.parametrize(("size", "overlap"), [(500, 75), (900, 150), (1400, 200)])
def test_sample_documents(
    name: str, sections: list[ExtractedSection], size: int, overlap: int
) -> None:
    document = DocumentRef("doc-1", 1, name, Visibility.GENERAL, None)
    chunker = RecursiveChunker(size, overlap)
    assert sections
    for section in sections:
        chunks = chunker.chunk(document, [section])
        assert max(len(chunk.text) for chunk in chunks) <= size
        lines = 2 if section.section else 1
        assert_all_text_is_found(section.text, [body(chunk, lines) for chunk in chunks])


def test_wiring_uses_the_settings(settings: Settings) -> None:
    changes = {"chunking_impl": Impl.REAL, "chunk_size": 200, "chunk_overlap": 20}
    chunker = _build_chunker(settings.model_copy(update=changes))
    chunks = chunker.chunk(DOCUMENT, [ExtractedSection(LONG_TEXT)])
    assert 100 < max(len(chunk.text) for chunk in chunks) <= 200
