"""docs/openapi.json is the contract that P3's frontend types are generated from."""

import json
from pathlib import Path

import yaml

from scripts.export_openapi import CONTRACT, main, render


def test_contract_is_up_to_date() -> None:
    assert CONTRACT.read_text(encoding="utf-8") == render(), (
        "The API changed. Run: python -m scripts.export_openapi"
    )


def test_yaml_copy_holds_the_same_document(tmp_path: Path) -> None:
    copy = tmp_path / "rag-assistant.yaml"
    contract = tmp_path / "openapi.json"
    main(["--yaml", str(copy)], contract=contract)
    assert yaml.safe_load(copy.read_text(encoding="utf-8")) == json.loads(render())
    assert contract.read_text(encoding="utf-8") == render()
