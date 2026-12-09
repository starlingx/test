"""Keywords for the 'system host-delete' command."""

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc


class SystemHostDeleteKeywords(BaseKeyword):
    """Keywords for deleting hosts via 'system host-delete'."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def host_delete_with_error(self, host_name: str) -> str:
        """Run a host delete that is expected to be rejected.

        Args:
            host_name (str): Host named in the 'system host-delete' command.

        Returns:
            str: The error message returned by the command.
        """
        output = self.ssh_connection.send(source_openrc(f"system host-delete {host_name}"))
        self.validate_cmd_rejection_return_code(self.ssh_connection)
        return "\n".join(output)
