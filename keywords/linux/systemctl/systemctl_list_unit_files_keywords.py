import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.systemctl.object.systemctl_unit_files_output import SystemCTLUnitFilesOutput


class SystemCTLListUnitFilesKeywords(BaseKeyword):
    """Keywords for 'systemctl list-unit-files' commands."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_unit_files(self, unit_pattern: str) -> SystemCTLUnitFilesOutput:
        """List the unit files that match a pattern.

        Runs: systemctl list-unit-files <unit_pattern> --no-legend

        The command exits with code 1 when nothing matches, so the return code is not validated
        and an empty output object is returned in that case.

        Args:
            unit_pattern (str): Unit name or glob pattern (for example 'barbican-api.service').

        Returns:
            SystemCTLUnitFilesOutput: Parsed unit file rows.
        """
        output = self.ssh_connection.send(f"systemctl list-unit-files {shlex.quote(unit_pattern)} --no-legend")
        return SystemCTLUnitFilesOutput(output)
