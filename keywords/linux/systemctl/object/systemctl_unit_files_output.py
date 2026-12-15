from typing import Union

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.systemctl.object.systemctl_unit_file_object import SystemCTLUnitFileObject
from keywords.linux.systemctl.object.systemctl_unit_file_state_enum import SystemCTLUnitFileState


class SystemCTLUnitFilesOutput:
    """Parses the output of 'systemctl list-unit-files <pattern> --no-legend'.

    A shell prompt line at the end of the output is skipped.
    """

    def __init__(self, unit_files_output: Union[str, list[str]]):
        """Constructor.

        Args:
            unit_files_output (Union[str, list[str]]): Raw output of 'systemctl list-unit-files'.
        """
        self.unit_files: list[SystemCTLUnitFileObject] = []
        self.parse_unit_files_output(unit_files_output)

    def parse_unit_files_output(self, unit_files_output: Union[str, list[str]]) -> None:
        """Fill the list of unit files from the raw output.

        Args:
            unit_files_output (Union[str, list[str]]): Raw output of 'systemctl list-unit-files'.

        Raises:
            KeywordException: If a row has fewer than two columns or an unknown state.
        """
        lines = unit_files_output.splitlines() if isinstance(unit_files_output, str) else unit_files_output
        for line in lines:
            stripped_line = line.strip()
            if not stripped_line or stripped_line.endswith("$"):
                continue
            columns = stripped_line.split()
            if len(columns) < 2:
                raise KeywordException(f"Unexpected list-unit-files row: '{stripped_line}'")
            try:
                state = SystemCTLUnitFileState(columns[1])
            except ValueError as exception:
                raise KeywordException(f"Unknown unit file state '{columns[1]}' in row: '{stripped_line}'") from exception
            preset = columns[2] if len(columns) > 2 else ""
            self.unit_files.append(SystemCTLUnitFileObject(columns[0], state, preset))

    def get_unit_files(self) -> list[SystemCTLUnitFileObject]:
        """Get all parsed unit file rows.

        Returns:
            list[SystemCTLUnitFileObject]: Unit file rows; empty when nothing matched.
        """
        return self.unit_files

    def get_unit_file_names(self) -> list[str]:
        """Get the names of the listed unit files.

        Returns:
            list[str]: Unit file names.
        """
        return [unit_file.get_unit_name() for unit_file in self.unit_files]
