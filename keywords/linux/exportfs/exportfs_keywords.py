"""Keywords for the 'exportfs' command."""

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.exportfs.object.exportfs_output import ExportfsOutput


class ExportfsKeywords(BaseKeyword):
    """Keywords for inspecting NFS exports."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_exports(self) -> ExportfsOutput:
        """Get the active NFS exports using 'exportfs -v'.

        Returns:
            ExportfsOutput: Parsed exports.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive("exportfs -v")
        self.validate_success_return_code(self.ssh_connection)
        return ExportfsOutput(output)
