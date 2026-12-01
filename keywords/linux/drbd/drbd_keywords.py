from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword


class DrbdKeywords(BaseKeyword):
    """Keywords for DRBD (Distributed Replicated Block Device) status operations."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Initialize DrbdKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        super().__init__()
        self.ssh_connection = ssh_connection

    def get_drbd_status(self) -> str:
        """Read /proc/drbd and return its contents as a string.

        Returns:
            str: Contents of /proc/drbd showing DRBD connection and sync status.
        """
        output = self.ssh_connection.send("cat /proc/drbd")
        self.validate_success_return_code(self.ssh_connection)
        if isinstance(output, list):
            return "\n".join(output)
        return output

    def is_connected_and_uptodate(self) -> bool:
        """Tell whether every DRBD resource is connected and fully synchronized.

        Reads /proc/drbd and checks each resource line (the lines that carry 'cs:') for
        'cs:Connected' and 'ds:UpToDate/UpToDate'. Roles are not checked, so the result
        is the same before and after a swact.

        Returns:
            bool: True if at least one resource is listed and all of them are Connected and UpToDate/UpToDate.
        """
        resource_lines = [line for line in self.get_drbd_status().splitlines() if "cs:" in line]
        if not resource_lines:
            return False
        return all("cs:Connected" in line and "ds:UpToDate/UpToDate" in line for line in resource_lines)
