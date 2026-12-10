"""Linux grep command keywords."""

import shlex
from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword


class GrepKeywords(BaseKeyword):
    """Generic Grep command operations."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize grep keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection for grep operations.
        """
        super().__init__()
        self.ssh_connection = ssh_connection

    def grep_and_extract_fields(self, pattern: str, file_path: str, tail_lines: Optional[int] = None, field_indices: Optional[list] = None, use_sudo: bool = False, field_separator: Optional[str] = None) -> str:
        """Grep pattern from file and extract specific fields.

        With use_sudo the command runs as root through the non-interactive sudo channel, so it can read files that
        only root can read. The interactive sudo mode is not used because it cuts the output at the first '@'. The
        command is wrapped in 'sh -c' so that the whole pipeline runs under sudo and the sudo prompt is not part of the output.

        Args:
            pattern (str): Pattern to search for.
            file_path (str): File path to search in.
            tail_lines (Optional[int]): Number of lines from tail. Defaults to None.
            field_indices (Optional[list]): Field indices to extract (1-based). Defaults to None.
            use_sudo (bool): Run the grep as root. Defaults to False.
            field_separator (Optional[str]): Field separator for the extraction, for example '=' for 'key=value' lines. Defaults to whitespace.

        Returns:
            str: Extracted fields as string.
        """
        cmd = f'grep "{pattern}" {file_path}'

        if tail_lines:
            cmd += f" | tail -{tail_lines}"

        if field_indices:
            awk_fields = ", ".join([f"\${i}" for i in field_indices])
            separator_option = f"-F {shlex.quote(field_separator)} " if field_separator else ""
            cmd += f' | awk {separator_option}"{{print {awk_fields}}}"'

        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(cmd)}") if use_sudo else self.ssh_connection.send(cmd)

        if isinstance(output, list):
            filtered_output = [line.strip().rstrip(":") for line in output if line.strip()]
            return filtered_output[0] if len(filtered_output) == 1 else filtered_output
        return output.strip().rstrip(":") if output and output.strip() else ""

    def get_match_count(self, pattern: str, file_path: str) -> int:
        """Count the number of lines matching a pattern in a file.

        Runs: grep -c "<pattern>" <file_path> || true

        Args:
            pattern (str): Pattern to search for.
            file_path (str): File path to search in.

        Returns:
            int: Number of matching lines (0 if no match or file not found).
        """
        cmd = f'grep -c "{pattern}" {file_path} || true'
        output = self.ssh_connection.send(cmd)
        result = output.strip() if isinstance(output, str) else output[0].strip()
        if result.isdigit():
            return int(result)
        return 0
