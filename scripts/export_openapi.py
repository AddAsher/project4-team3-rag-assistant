"""Write the API's OpenAPI document to docs/openapi.json, the contract with P3.

    python -m scripts.export_openapi

Run it after every change to a route or schema; a test fails when the file is out of date.
P3 keeps its contracts as YAML and generates the chat page's types from them. To update that copy:

    python -m scripts.export_openapi --yaml <P3 folder>/contracts/openapi/rag-assistant.yaml
"""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from app.core.config import AppEnv, Settings
from app.main import create_app

CONTRACT = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"


def build() -> dict[str, Any]:
    # Fixed settings: the document must not depend on someone's .env. Nothing connects here.
    settings = Settings(
        _env_file=None,
        app_env=AppEnv.TEST,
        database_url="postgresql+psycopg://unused:unused@127.0.0.1:1/unused",
    )
    return create_app(settings).openapi()


def render() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def main(arguments: Sequence[str] | None = None, contract: Path = CONTRACT) -> None:
    parser = argparse.ArgumentParser(description="Write the OpenAPI contract.")
    parser.add_argument("--yaml", type=Path, help="also write a YAML copy, for P3")
    options = parser.parse_args(arguments)
    contract.write_text(render(), encoding="utf-8", newline="\n")
    if options.yaml is not None:
        text = yaml.safe_dump(build(), sort_keys=False, allow_unicode=True, width=100)
        options.yaml.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
