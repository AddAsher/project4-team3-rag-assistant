"""Reads sample_docs/manifest.json: which sample documents there are, and how to upload them."""

import json
from dataclasses import dataclass
from pathlib import Path

from app.domain.types import SourceType, Visibility

SAMPLE_DOCS = Path(__file__).resolve().parent.parent / "sample_docs"


@dataclass(frozen=True)
class SampleDocument:
    path: Path
    source_type: SourceType
    visibility: Visibility
    course_id: str | None


def read_manifest(folder: Path = SAMPLE_DOCS) -> list[SampleDocument]:
    """In the order of the file. Raises ValueError or KeyError when an entry isn't valid."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return [
        SampleDocument(
            path=folder / entry["file"],
            source_type=SourceType(entry["source_type"]),
            visibility=Visibility(entry["visibility"]),
            course_id=entry["course_id"],
        )
        for entry in manifest["documents"]
    ]
