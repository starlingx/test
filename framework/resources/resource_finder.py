# This utility file contains functions to help the code find the path to resource files
# when starlingx gets used as a submodule, or from outside code.
import os.path
from pathlib import Path
from typing import List


def get_stx_repo_root() -> str:
    """
    Find the full path to the repository root.

    Uses the position of the current file relative to the root of the repo.

    Returns:
        str: The absolute path to the repository root.

    Example:
        >>> get_repo_root()
        will return /home/user/repo/starlingx
    """
    path_of_this_file = Path(__file__)

    # This file is in framework/resources/resource_finder.py, so go up 3 levels
    root_folder = path_of_this_file.parent.parent.parent
    return root_folder.as_posix()


def get_stx_resource_search_paths(relative_path: str) -> List[str]:
    """
    Get the locations where a relative resource path is looked up, in priority order.

    The first location is the StarlingX root. The second is the root of the repository that embeds
    StarlingX (the parent folder of the StarlingX root), which lets resources kept outside the submodule
    be referenced with a relative path.

    Args:
        relative_path (str): The relative path to the resource.

    Returns:
        List[str]: The candidate full paths, highest priority first.

    Example:
        >>> get_stx_resource_search_paths("resources/file.json5")
        will return ['/home/user/repo/starlingx/resources/file.json5', '/home/user/repo/resources/file.json5']
    """
    root_folder_of_stx = Path(get_stx_repo_root())
    return [
        Path(root_folder_of_stx, relative_path).as_posix(),
        Path(root_folder_of_stx.parent, relative_path).as_posix(),
    ]


def get_stx_resource_path(relative_path: str) -> str:
    """
    This function will get the full path to the resource from the relative_path provided.

    This will allow projects that use StarlingX as a submodule to still find resource files using the relative path.

    The path is first resolved against the StarlingX root. When no file exists there, the root of the
    repository that embeds StarlingX is tried. If neither location has the file, the path under the
    StarlingX root is returned.

    Args:
        relative_path (str): The relative path to the resource.

    Returns:
        str: The full path to the resource.

    Example:
        >>> get_resource_path("framework/resources/resource_finder.py")
        will return /home/user/repo/starlingx/framework/resources/resource_finder.py
    """
    # check to see if the path really is relative, if not just return the path
    if os.path.isabs(relative_path):
        return relative_path

    search_paths = get_stx_resource_search_paths(relative_path)
    for candidate in search_paths:
        if os.path.exists(candidate):
            return candidate

    return search_paths[0]
