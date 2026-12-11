import os

from framework.resources import resource_finder


def test_resource_finder():
    """
    Verify that the resource_finder can find the full path to the resources appropriately.
    """
    resource_full_path = resource_finder.get_stx_resource_path("framework/resources/resource_finder.py")
    assert os.path.isfile(resource_full_path)


def test_resource_finder_falls_back_to_embedding_repo(tmp_path, monkeypatch):
    """
    Verify that a relative path missing from the StarlingX root is found in the repository embedding StarlingX.
    """
    stx_root = tmp_path / "starlingx"
    stx_root.mkdir()
    outer_file = tmp_path / "outside" / "lab" / "file.json5"
    outer_file.parent.mkdir(parents=True)
    outer_file.write_text("{}\n")
    monkeypatch.setattr(resource_finder, "get_stx_repo_root", lambda: stx_root.as_posix())

    assert resource_finder.get_stx_resource_path("outside/lab/file.json5") == outer_file.as_posix()


def test_resource_finder_prefers_stx_root_and_keeps_missing_under_stx(tmp_path, monkeypatch):
    """
    Verify that the StarlingX root wins when both exist, and a missing file resolves under the StarlingX root.
    """
    stx_root = tmp_path / "starlingx"
    stx_root.mkdir()
    (stx_root / "a.json5").write_text("{}\n")
    (tmp_path / "a.json5").write_text("{}\n")
    monkeypatch.setattr(resource_finder, "get_stx_repo_root", lambda: stx_root.as_posix())

    assert resource_finder.get_stx_resource_path("a.json5") == (stx_root / "a.json5").as_posix()
    assert resource_finder.get_stx_resource_path("missing.json5") == (stx_root / "missing.json5").as_posix()


def test_resource_finder_absolute_path_is_unchanged(tmp_path):
    """
    Verify that an absolute path is returned as it is, even when the file does not exist.
    """
    absolute_path = (tmp_path / "missing.json5").as_posix()

    assert resource_finder.get_stx_resource_path(absolute_path) == absolute_path


def test_resource_finder_search_paths_order(tmp_path, monkeypatch):
    """
    Verify that the search paths list the StarlingX root first and the embedding repository second.
    """
    stx_root = tmp_path / "starlingx"
    monkeypatch.setattr(resource_finder, "get_stx_repo_root", lambda: stx_root.as_posix())

    assert resource_finder.get_stx_resource_search_paths("x/y.json5") == [
        (stx_root / "x" / "y.json5").as_posix(),
        (tmp_path / "x" / "y.json5").as_posix(),
    ]
