import re
from typing import Optional, Union

from framework.exceptions.keyword_exception import KeywordException


class ProcessInfoOutput:
    """Parses the owner, the nice value, the open-file limits and chosen environment variables of one process.

    A shell prompt line at the end of an output is skipped.
    """

    UNLIMITED = -1
    OPEN_FILES_PATTERN = re.compile(r"Max open files\s+(\S+)\s+(\S+)")

    def __init__(self, ps_output: Union[str, list[str]], limits_output: Union[str, list[str]], environment_output: Union[str, list[str]]):
        """Constructor.

        Args:
            ps_output (Union[str, list[str]]): Output of 'ps -o user=,ni= -p <pid>'.
            limits_output (Union[str, list[str]]): Output of "grep 'Max open files' /proc/<pid>/limits".
            environment_output (Union[str, list[str]]): The NAME=value lines of the process environment that were selected.
        """
        self.environment: dict[str, str] = {}
        self.user, self.nice = self._parse_user_and_nice(ps_output)
        self.open_files_soft_limit, self.open_files_hard_limit = self._parse_open_files_limits(limits_output)
        self._parse_environment(environment_output)

    @staticmethod
    def _get_lines(output: Union[str, list[str]]) -> list[str]:
        """Split an output into stripped lines without blank lines and prompt lines.

        Args:
            output (Union[str, list[str]]): Raw output.

        Returns:
            list[str]: The lines that carry data.
        """
        lines = output.splitlines() if isinstance(output, str) else output
        stripped_lines = [line.strip() for line in lines]
        return [line for line in stripped_lines if line and not line.endswith("$")]

    def _parse_user_and_nice(self, ps_output: Union[str, list[str]]) -> tuple[str, int]:
        """Read the owner and the nice value.

        Args:
            ps_output (Union[str, list[str]]): Output of 'ps -o user=,ni= -p <pid>'.

        Returns:
            tuple[str, int]: Owner and nice value.

        Raises:
            KeywordException: If the output is not one line with two columns.
        """
        lines = self._get_lines(ps_output)
        columns = lines[0].split() if lines else []
        if len(lines) != 1 or len(columns) != 2 or not re.fullmatch(r"-?\d+", columns[1]):
            raise KeywordException(f"Unexpected ps output: {lines}")
        return columns[0], int(columns[1])

    def _parse_open_files_limits(self, limits_output: Union[str, list[str]]) -> tuple[int, int]:
        """Read the soft and hard open-file limits.

        Args:
            limits_output (Union[str, list[str]]): Output of "grep 'Max open files' /proc/<pid>/limits".

        Returns:
            tuple[int, int]: Soft and hard limit; UNLIMITED when the limit is 'unlimited'.

        Raises:
            KeywordException: If no 'Max open files' line is found.
        """
        for line in self._get_lines(limits_output):
            match = self.OPEN_FILES_PATTERN.search(line)
            if match:
                return self._to_limit(match.group(1)), self._to_limit(match.group(2))
        raise KeywordException(f"No 'Max open files' line in: {limits_output}")

    def _to_limit(self, limit_text: str) -> int:
        """Convert one limit column.

        Args:
            limit_text (str): Number or 'unlimited'.

        Returns:
            int: The limit; UNLIMITED for 'unlimited'.

        Raises:
            KeywordException: If the text is neither a number nor 'unlimited'.
        """
        if limit_text == "unlimited":
            return self.UNLIMITED
        if not limit_text.isdigit():
            raise KeywordException(f"Unexpected open files limit: '{limit_text}'")
        return int(limit_text)

    def _parse_environment(self, environment_output: Union[str, list[str]]) -> None:
        """Fill the environment variables from NAME=value lines.

        Args:
            environment_output (Union[str, list[str]]): The selected NAME=value lines; empty when none was set.
        """
        for line in self._get_lines(environment_output):
            name, separator, value = line.partition("=")
            if separator:
                self.environment[name] = value

    def get_user(self) -> str:
        """Get the owner of the process.

        Returns:
            str: Owner of the process.
        """
        return self.user

    def get_nice(self) -> int:
        """Get the nice value of the process.

        Returns:
            int: Nice value.
        """
        return self.nice

    def get_open_files_soft_limit(self) -> int:
        """Get the soft limit of open files.

        Returns:
            int: Soft limit; UNLIMITED when unlimited.
        """
        return self.open_files_soft_limit

    def get_open_files_hard_limit(self) -> int:
        """Get the hard limit of open files.

        Returns:
            int: Hard limit; UNLIMITED when unlimited.
        """
        return self.open_files_hard_limit

    def get_environment_value(self, variable_name: str) -> Optional[str]:
        """Get the value of one of the selected environment variables.

        Args:
            variable_name (str): Name of the variable.

        Returns:
            Optional[str]: The value, or None when the variable is not set.
        """
        return self.environment.get(variable_name)
