import shlex

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.systemctl.object.systemctl_unit_file_state_enum import SystemCTLUnitFileState


class SystemCTLIsEnabledKeywords(BaseKeyword):
    """Keywords for 'systemctl is-enabled' commands."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_unit_file_state(self, unit_name: str) -> SystemCTLUnitFileState:
        """Get the unit file state of a unit.

        Runs: systemctl is-enabled <unit_name>

        The command exits with a non-zero code for states such as 'disabled' and 'not-found',
        so the return code is not validated.

        Args:
            unit_name (str): The systemd unit name (for example 'barbican-api.service').

        Returns:
            SystemCTLUnitFileState: The unit file state printed by the command.

        Raises:
            KeywordException: If the command prints no state or a state that is not known.
        """
        output = self.ssh_connection.send(f"systemctl is-enabled {shlex.quote(unit_name)}")
        lines = output.splitlines() if isinstance(output, str) else output
        state_lines = [line.strip() for line in lines if line.strip() and not line.strip().endswith("$")]
        if not state_lines:
            raise KeywordException(f"'systemctl is-enabled {unit_name}' printed no state")
        try:
            return SystemCTLUnitFileState(state_lines[0])
        except ValueError as exception:
            raise KeywordException(f"Unknown unit file state '{state_lines[0]}' for {unit_name}") from exception
