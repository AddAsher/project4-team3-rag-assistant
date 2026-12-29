"""Content validation and bounded, citation preserving extraction for M1."""

import io
import multiprocessing
import re
from multiprocessing.connection import Connection
from pathlib import PurePosixPath

from bs4 import BeautifulSoup, Comment, Tag
from bs4.element import NavigableString
from pypdf import PdfReader

from app.core.errors import UnsupportedFileError, ValidationFailedError
from app.domain.types import ExtractedSection, SourceFormat


def detect_format(content: bytes, filename: str) -> SourceFormat:
    if not content:
        raise ValidationFailedError()
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if content.startswith(b"%PDF-"):
        if extension == ".pdf":
            return SourceFormat.PDF
        raise UnsupportedFileError()
    formats = {
        ".md": SourceFormat.MARKDOWN,
        ".txt": SourceFormat.TEXT,
        ".html": SourceFormat.HTML,
        ".htm": SourceFormat.HTML,
    }
    if extension not in formats or b"\0" in content:
        raise UnsupportedFileError()
    try:
        content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UnsupportedFileError() from None
    return formats[extension]


def _pdf_extract(content: bytes, max_pages: int, connection: Connection) -> None:
    # A child process must never send parser messages or source text to a log.
    import logging

    logging.disable(logging.CRITICAL)
    try:
        reader = PdfReader(io.BytesIO(content), strict=True)
        if reader.is_encrypted or len(reader.pages) > max_pages:
            connection.send(None)
        else:
            connection.send(
                [
                    ExtractedSection(page.extract_text() or "", page=number)
                    for number, page in enumerate(reader.pages, 1)
                ]
            )
    except Exception:
        connection.send(None)
    finally:
        connection.close()


class TextExtractor:
    def __init__(self, max_pdf_pages: int = 300, timeout_seconds: float = 60) -> None:
        self.max_pdf_pages = max_pdf_pages
        self.timeout_seconds = timeout_seconds

    def extract(self, content: bytes, source_format: SourceFormat) -> list[ExtractedSection]:
        if source_format is SourceFormat.PDF:
            return self._pdf(content)
        try:
            text = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            raise UnsupportedFileError() from None
        if "\0" in text:
            raise UnsupportedFileError()
        if source_format is SourceFormat.MARKDOWN:
            return self._markdown(text)
        if source_format is SourceFormat.HTML:
            return self._html(text)
        return [ExtractedSection(text)] if text.strip() else []

    def _pdf(self, content: bytes) -> list[ExtractedSection]:
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=_pdf_extract, args=(content, self.max_pdf_pages, sender))
        try:
            process.start()
            sender.close()
            if not receiver.poll(self.timeout_seconds):
                raise UnsupportedFileError()
            try:
                result = receiver.recv()
            except EOFError:
                raise UnsupportedFileError() from None
            if result is None:
                raise UnsupportedFileError()
            return list(result)
        finally:
            receiver.close()
            sender.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join()
                process.close()

    @staticmethod
    def _markdown(text: str) -> list[ExtractedSection]:
        sections: list[ExtractedSection] = []
        heading: str | None = None
        lines: list[str] = []
        fence: str | None = None
        fence_size = 0

        def flush() -> None:
            body = "\n".join(lines).strip()
            if body:
                sections.append(ExtractedSection(body, section=heading))
            lines.clear()

        for line in text.splitlines():
            marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if marker:
                run = marker[1]
                if fence is None:
                    fence, fence_size = run[0], len(run)
                elif run[0] == fence and len(run) >= fence_size and not marker[2].strip():
                    fence = None
                lines.append(line)
                continue
            match = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line) if fence is None else None
            if match:
                flush()
                heading = match[1]
            elif (
                fence is None
                and lines
                and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line)
                and lines[-1].strip()
            ):
                title = lines.pop().strip()
                flush()
                heading = title
            else:
                lines.append(line)
        flush()
        return sections

    @staticmethod
    def _html(text: str) -> list[ExtractedSection]:
        soup = BeautifulSoup(text, "html.parser")
        for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
            comment.extract()
        for tag in list(soup.find_all(True)):
            if tag.parent is None:
                continue
            style = re.sub(r"\s+", "", str(tag.get("style", ""))).lower()
            if (
                tag.name
                in {"head", "script", "style", "nav", "footer", "iframe", "noscript", "template"}
                or tag.has_attr("hidden")
                or str(tag.get("aria-hidden", "")).lower() == "true"
                or "display:none" in style
                or "visibility:hidden" in style
            ):
                tag.decompose()
        for table in soup.find_all("table"):
            rows = table.find_all("tr")
            headers: list[str] = []
            rendered: list[str] = []
            for row in rows:
                cells = row.find_all(["th", "td"], recursive=False)
                values = [cell.get_text(" ", strip=True) for cell in cells]
                if cells and all(cell.name == "th" for cell in cells):
                    headers = values
                    continue
                rendered.append(
                    " | ".join(
                        f"{headers[i] if i < len(headers) else f'Column {i + 1}'}: {value}"
                        for i, value in enumerate(values)
                    )
                )
            table.replace_with(NavigableString("\n" + "\n".join(rendered) + "\n"))
        sections: list[ExtractedSection] = []
        heading: str | None = None
        fragments: list[str] = []

        def flush() -> None:
            body = "\n".join(
                line.strip() for line in "".join(fragments).splitlines() if line.strip()
            )
            if body:
                sections.append(ExtractedSection(body, section=heading))
            fragments.clear()

        def walk(node: Tag | NavigableString) -> None:
            nonlocal heading
            if isinstance(node, NavigableString):
                fragments.append(str(node))
            elif re.fullmatch(r"h[1-6]", node.name or ""):
                flush()
                heading = node.get_text(" ", strip=True)
            else:
                block = node.name in {"p", "div", "li", "br", "section", "article", "ul", "ol"}
                if block:
                    fragments.append("\n")
                for child in node.children:
                    if isinstance(child, (Tag, NavigableString)):
                        walk(child)
                if block:
                    fragments.append("\n")

        walk(soup)
        flush()
        return sections
