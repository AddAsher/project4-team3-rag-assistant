from pathlib import Path

import pytest

from app.core.errors import UnsupportedFileError, ValidationFailedError
from app.domain.types import SourceFormat
from app.services.extraction import TextExtractor, detect_format


def test_markdown_headings_ignore_fenced_code():
    sections = TextExtractor().extract(
        b"# One\r\nBody\r\n```python\n# code\n```\n## Two\n- item", SourceFormat.MARKDOWN
    )
    assert [s.section for s in sections] == ["One", "Two"]
    assert "# code" in sections[0].text
    assert sections[1].text == "- item"


def test_html_removes_hidden_content_and_labels_table_columns():
    content = b"""<h1>Costs</h1><p>Public</p><div hidden>secret</div>
    <script>bad</script><!--comment--><p style="DISPLAY: none">invisible</p>
    <table><tr><th>Item</th><th>Price</th></tr><tr><td>Book</td><td>10</td></tr></table>"""
    [section] = TextExtractor().extract(content, SourceFormat.HTML)
    assert section.section == "Costs"
    assert "Item: Book | Price: 10" in section.text
    assert all(word not in section.text for word in ["secret", "bad", "comment", "invisible"])


@pytest.mark.parametrize("name", ["image-named.pdf", "binary-named.txt", "windows-1252.txt"])
def test_bad_signatures(name):
    with pytest.raises(UnsupportedFileError):
        detect_format((Path("tests/fixtures/documents") / name).read_bytes(), name)


def test_empty_upload():
    with pytest.raises(ValidationFailedError):
        detect_format(b"", "empty.txt")


@pytest.mark.parametrize("name", ["broken.pdf", "password.pdf"])
def test_unreadable_pdf(name):
    with pytest.raises(UnsupportedFileError):
        TextExtractor().extract(
            (Path("tests/fixtures/documents") / name).read_bytes(), SourceFormat.PDF
        )


def test_blank_and_line_endings():
    assert TextExtractor().extract(b" \r\n", SourceFormat.MARKDOWN) == []
    [section] = TextExtractor().extract(b"a\r\nb\rc", SourceFormat.TEXT)
    assert section.text == "a\nb\nc"


def test_pdf_limits_and_timeout():
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    stream = io.BytesIO()
    writer.write(stream)
    with pytest.raises(UnsupportedFileError):
        TextExtractor(max_pdf_pages=1).extract(stream.getvalue(), SourceFormat.PDF)
    with pytest.raises(UnsupportedFileError):
        TextExtractor(timeout_seconds=0.001).extract(stream.getvalue(), SourceFormat.PDF)


def test_sample_manifest_formats_extract():
    import json

    manifest = json.loads(Path("sample_docs/manifest.json").read_text())
    entries = manifest if isinstance(manifest, list) else manifest["documents"]
    for entry in entries:
        path = Path("sample_docs") / entry["file"]
        content = path.read_bytes()
        assert any(
            s.text.strip()
            for s in TextExtractor().extract(content, detect_format(content, path.name))
        )


@pytest.mark.parametrize("content", [b"\xff", b"text\0binary"])
def test_extractor_rejects_invalid_text_even_without_upload_validation(content):
    with pytest.raises(UnsupportedFileError):
        TextExtractor().extract(content, SourceFormat.TEXT)


def test_pdf_signature_requires_pdf_extension():
    with pytest.raises(UnsupportedFileError):
        detect_format(b"%PDF-1.7", "disguised.txt")


def test_setext_headings_and_tilde_fences():
    sections = TextExtractor().extract(
        b"Title\n=====\nFirst\n~~~\n## code\n~~~\nNext\n----\nLast", SourceFormat.MARKDOWN
    )
    assert [section.section for section in sections] == ["Title", "Next"]
    assert "## code" in sections[0].text
    assert sections[1].text == "Last"
