"""Keywords for reading the /etc/hosts file."""

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.linux.hosts.object.hosts_file_output import HostsFileOutput


class HostsFileKeywords(BaseKeyword):
    """Keywords for the /etc/hosts file."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_hosts_file(self) -> HostsFileOutput:
        """Read and parse /etc/hosts.

        Returns:
            HostsFileOutput: Parsed entries.
        """
        output = FileKeywords(self.ssh_connection).read_file("/etc/hosts")
        self.validate_success_return_code(self.ssh_connection)
        return HostsFileOutput(output)
