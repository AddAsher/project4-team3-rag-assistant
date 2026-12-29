from pathlib import Path

import pytest

from app.core.config import Impl, Settings
from scripts import preview_chunks
from scripts.preview_chunks import main, read_sections
from scripts.sample_docs import SAMPLE_DOCS


@pytest.fixture(autouse=True)
def use_test_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(preview_chunks, "load_settings", lambda: settings)


def test_headings_in_code_blocks_are_not_sections() -> None:
    sections = read_sections(SAMPLE_DOCS / "react-development-guide.md")
    names = [section.section for section in sections]
    assert "Module 2: State and events" in names
    assert not any("This line starts with a hash" in str(name) for name in names)
    assert all(section.text.strip() for section in sections)


def test_pdf_pages_and_html_headings() -> None:
    pages = read_sections(SAMPLE_DOCS / "java-fundamentals-guide.pdf")
    assert [section.page for section in pages] == list(range(1, len(pages) + 1))
    html = read_sections(SAMPLE_DOCS / "python-data-analysis-guide.html")
    assert len({section.section for section in html}) > 2
    assert not any("<" in section.text for section in html)
    # Table cells stay apart.
    assert any("Part Weight" in " ".join(section.text.split()) for section in html)


def test_shows_one_document(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(SAMPLE_DOCS / "learning-policy.md")]) == 0
    shown = capsys.readouterr().out
    assert "learning-policy-v1-c0000" in shown
    assert "Late submissions" in shown
    for word in ("chunks", "shortest", "average", "longest"):
        assert word in shown


def test_compares_three_settings(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--compare"]) == 0
    shown = capsys.readouterr().out
    assert "10 documents" in shown
    for setting in ("500/75", "900/150", "1400/200"):
        assert setting in shown


def test_a_file_without_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = tmp_path / "empty.md"
    empty.write_text("")
    assert main([str(empty), "--compare"]) == 0
    assert main([str(empty)]) == 0
    assert "No text" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["missing.md", "picture.png"])
def test_unusable_files(tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    if name == "picture.png":
        (tmp_path / name).write_bytes(b"x")
    assert main([str(tmp_path / name)]) == 1
    assert name in capsys.readouterr().err


def test_uses_the_configured_extractor(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import dependencies
    from app.stubs.ingestion import StubTextExtractor

    monkeypatch.setattr(dependencies, "_build_ingestion", lambda *_: None)
    monkeypatch.setattr(dependencies, "_build_extractor", lambda *_: StubTextExtractor())
    real = settings.model_copy(update={"ingestion_impl": Impl.REAL})
    monkeypatch.setattr(preview_chunks, "load_settings", lambda: real)
    assert main([str(SAMPLE_DOCS / "learning-policy.md")]) == 0
    assert "Text of the second page." in capsys.readouterr().out
