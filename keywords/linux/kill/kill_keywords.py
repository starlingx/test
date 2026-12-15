from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword


class KillKeywords(BaseKeyword):
    """Keywords for the kill command."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the host where the process runs.
        """
        self.ssh_connection = ssh_connection

    def kill_process(self, pid: int, signal: str = "KILL") -> None:
        """Send a signal to a process, as root.

        Args:
            pid (int): Process id.
            signal (str): Signal name or number. Defaults to 'KILL'.
        """
        self.ssh_connection.send_as_sudo(f"kill -{signal} {pid}")
        self.validate_success_return_code(self.ssh_connection)
