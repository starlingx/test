"""Parser for 'exportfs -v'."""

import re
from typing import List

from keywords.linux.exportfs.object.exportfs_entry_object import ExportfsEntryObject


class ExportfsOutput:
    """Parsed 'exportfs -v' output."""

    def __init__(self, exportfs_lines: List[str]) -> None:
        """Constructor.

        A long path is printed on its own line, followed by an indented client line.

        Args:
            exportfs_lines (List[str]): Output lines of the command.
        """
        text = "".join(line if line.endswith("\n") else f"{line}\n" for line in exportfs_lines)
        matches = re.findall(r"^(/\S+)\s+(\S+?)\(([^)]*)\)", text, re.MULTILINE)
        self.exports = [ExportfsEntryObject(path, client, options) for path, client, options in matches]

    def get_exports(self) -> List[ExportfsEntryObject]:
        """Getter for all exports.

        Returns:
            List[ExportfsEntryObject]: All exports.
        """
        return self.exports

    def get_exports_for_path(self, path: str) -> List[ExportfsEntryObject]:
        """Get the exports of one directory.

        Args:
            path (str): Exported directory.

        Returns:
            List[ExportfsEntryObject]: One entry per client.
        """
        return [export for export in self.exports if export.get_path() == path]
