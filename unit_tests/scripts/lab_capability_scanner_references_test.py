"""Unit tests for the subcloud and secondary system controller references written by the lab capability scanner."""

import copy
import json
from pathlib import Path
from typing import Optional

import json5
import pytest

from config.lab.objects.lab_config import LabConfig
from framework.resources import resource_finder
from framework.resources.resource_finder import get_stx_resource_path
from scripts.lab_capability_scanner import _build_config_dict

# Loaded at import time, before any test redirects the StarlingX root.
with open(get_stx_resource_path("config/lab/files/template_simplex.json5")) as _template_file:
    _TEMPLATE = json5.load(_template_file)


def _write_lab(directory: Path, relative_name: str, lab_name: str, extra: Optional[dict] = None) -> str:
    """
    Write a lab config file based on the simplex template.

    Args:
        directory (Path): folder that holds the file.
        relative_name (str): file name relative to directory.
        lab_name (str): name to give the lab.
        extra (Optional[dict]): additional keys to add to the lab config.

    Returns:
        str: the full path of the file.
    """
    lab_dict = copy.deepcopy(_TEMPLATE)
    lab_dict["lab_name"] = lab_name
    lab_dict["floating_ip"] = "10.44.10.179"
    lab_dict.pop("subclouds", None)
    lab_dict.pop("secondary_system_controller", None)
    lab_dict.update(extra or {})
    path = directory / relative_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(lab_dict))
    return path.as_posix()


@pytest.fixture
def embedding_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """
    Create a fake repository that embeds StarlingX and point the resource finder at it.

    Args:
        tmp_path (Path): pytest temporary directory.
        monkeypatch (pytest.MonkeyPatch): pytest monkeypatch fixture.

    Returns:
        Path: the root of the embedding repository.
    """
    stx_root = tmp_path / "starlingx"
    stx_root.mkdir()
    monkeypatch.setattr(resource_finder, "get_stx_repo_root", lambda: stx_root.as_posix())
    return tmp_path


def test_scanner_keeps_relative_subcloud_and_secondary_references(embedding_repo: Path):
    """Writing a lab config back keeps the relative subcloud and secondary system controller values."""
    _write_lab(embedding_repo, "labs/main/subcloud1.json5", "subcloud1")
    _write_lab(embedding_repo, "labs/main-1/lab_config.json5", "main-1")
    main_file = _write_lab(
        embedding_repo,
        "labs/main/lab_config.json5",
        "main",
        {"subclouds": {"subcloud1": "labs/main/subcloud1.json5"}, "secondary_system_controller": "labs/main-1/lab_config.json5"},
    )

    config = _build_config_dict(LabConfig(main_file))

    assert config["subclouds"] == {"subcloud1": "labs/main/subcloud1.json5"}
    assert config["secondary_system_controller"] == "labs/main-1/lab_config.json5"


def test_scanner_keeps_absolute_references(embedding_repo: Path):
    """Writing a lab config back keeps an absolute subcloud value as it is."""
    subcloud_file = _write_lab(embedding_repo, "labs/main/subcloud1.json5", "subcloud1")
    main_file = _write_lab(embedding_repo, "labs/main/lab_config.json5", "main", {"subclouds": {"subcloud1": subcloud_file}})

    assert _build_config_dict(LabConfig(main_file))["subclouds"] == {"subcloud1": subcloud_file}
