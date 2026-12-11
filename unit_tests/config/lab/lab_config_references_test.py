"""Unit tests for the subcloud and secondary system controller references of the lab config."""

import copy
import json
from pathlib import Path

import json5
import pytest

from config.lab.objects.lab_config import LabConfig
from framework.resources import resource_finder
from framework.resources.resource_finder import get_stx_resource_path

# Loaded at import time, before any test redirects the StarlingX root.
with open(get_stx_resource_path("config/lab/files/template_simplex.json5")) as _template_file:
    _TEMPLATE = json5.load(_template_file)


def _lab_dict(lab_name: str) -> dict:
    """
    Build a lab config dictionary from the simplex template.

    Args:
        lab_name (str): name to give the lab.

    Returns:
        dict: the lab config dictionary.
    """
    lab_dict = copy.deepcopy(_TEMPLATE)
    lab_dict["lab_name"] = lab_name
    lab_dict["floating_ip"] = "10.44.10.179"
    lab_dict.pop("subclouds", None)
    lab_dict.pop("secondary_system_controller", None)
    return lab_dict


def _write_lab(directory: Path, relative_name: str, lab_dict: dict) -> str:
    """
    Write a lab config file.

    Args:
        directory (Path): folder that holds the file.
        relative_name (str): file name relative to directory.
        lab_dict (dict): content of the lab config.

    Returns:
        str: the full path of the file.
    """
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


def test_relative_subcloud_and_secondary_are_resolved_and_remembered(embedding_repo: Path):
    """Relative references load from the embedding repository and keep their written value."""
    subcloud_file = _write_lab(embedding_repo, "labs/main/subcloud1.json5", _lab_dict("subcloud1"))
    secondary_file = _write_lab(embedding_repo, "labs/main-1/lab_config.json5", _lab_dict("main-1"))
    main_dict = _lab_dict("main")
    main_dict["subclouds"] = {"subcloud1": "labs/main/subcloud1.json5"}
    main_dict["secondary_system_controller"] = "labs/main-1/lab_config.json5"
    main_file = _write_lab(embedding_repo, "labs/main/lab_config.json5", main_dict)

    lab_config = LabConfig(main_file)

    assert [subcloud.get_lab_name() for subcloud in lab_config.get_subclouds()] == ["subcloud1"]
    assert lab_config.get_secondary_system_controller_name() == "main-1"
    assert lab_config.get_config_reference(subcloud_file) == "labs/main/subcloud1.json5"
    assert lab_config.get_config_reference(secondary_file) == "labs/main-1/lab_config.json5"


def test_absolute_reference_is_remembered_as_written(embedding_repo: Path):
    """An absolute reference stays absolute."""
    subcloud_file = _write_lab(embedding_repo, "labs/main/subcloud1.json5", _lab_dict("subcloud1"))
    main_dict = _lab_dict("main")
    main_dict["subclouds"] = {"subcloud1": subcloud_file}
    main_file = _write_lab(embedding_repo, "labs/main/lab_config.json5", main_dict)

    assert LabConfig(main_file).get_config_reference(subcloud_file) == subcloud_file


def test_unreferenced_file_gets_its_own_path(embedding_repo: Path):
    """A file that the lab config does not reference is returned unchanged."""
    main_file = _write_lab(embedding_repo, "labs/main/lab_config.json5", _lab_dict("main"))

    assert LabConfig(main_file).get_config_reference("/some/other/file.json5") == "/some/other/file.json5"


def test_missing_relative_reference_lists_searched_locations(embedding_repo: Path):
    """A relative reference that does not exist reports every location that was searched."""
    main_dict = _lab_dict("main")
    main_dict["subclouds"] = {"subcloud1": "labs/missing/subcloud1.json5"}
    main_file = _write_lab(embedding_repo, "labs/main/lab_config.json5", main_dict)

    with pytest.raises(FileNotFoundError) as error:
        LabConfig(main_file)

    assert (embedding_repo / "starlingx" / "labs/missing/subcloud1.json5").as_posix() in str(error.value)
    assert (embedding_repo / "labs/missing/subcloud1.json5").as_posix() in str(error.value)
