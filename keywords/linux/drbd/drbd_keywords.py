import re
import shlex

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

    def get_resource_status_text(self, resource_name: str) -> str:
        """Get the 'drbdadm status' output of the given DRBD resource.

        'drbdadm' is run with sudo because the DRBD administration tool needs root privileges.

        Args:
            resource_name (str): the name of the DRBD resource to query.

        Returns:
            str: the status output of the resource, as a single lower cased string.
        """
        output = self.ssh_connection.send_as_sudo(f"drbdadm status {shlex.quote(resource_name)}")
        self.validate_success_return_code(self.ssh_connection)
        output_text = "\n".join(output) if isinstance(output, list) else output
        return output_text.lower()

    def is_path_on_drbd(self, path: str) -> bool:
        """Return whether the filesystem that backs the given path is a DRBD device.

        'df' reports the device that the path is mounted from, so a DRBD backed path shows a 'drbd'
        device while a locally backed one does not.

        Args:
            path (str): the path whose backing filesystem is inspected.

        Returns:
            bool: True when the path is mounted on a DRBD device, False otherwise.
        """
        output = self.ssh_connection.send(f"df {shlex.quote(path)}")
        self.validate_success_return_code(self.ssh_connection)
        output_text = "\n".join(output) if isinstance(output, list) else output
        # Only the filesystem column of each line is matched against a DRBD device (e.g. /dev/drbd0), so a
        # mount point or a path that merely contains the word "drbd" does not give a false positive.
        filesystems = [line.split()[0].lower() for line in output_text.splitlines() if line.split()]
        return any(filesystem.startswith("/dev/drbd") or filesystem.startswith("drbd") for filesystem in filesystems)

    def is_resource_synced(self, resource_name: str) -> bool:
        """Return whether the local disk of the given DRBD resource is UpToDate.

        Only the local disk state counts, so a peer that is reported as UpToDate does not hide a local
        disk that is not. 'disk:UpToDate' is the DRBD 9 form and 'ds:UpToDate' is the DRBD 8 form.

        Args:
            resource_name (str): the name of the DRBD resource to query.

        Returns:
            bool: True when the local disk of the resource is UpToDate, False otherwise.
        """
        status_text = self.get_resource_status_text(resource_name)
        return re.search(r"(?<!peer-)\b(?:disk|ds):uptodate\b", status_text) is not None

    def is_resource_connected(self, resource_name: str) -> bool:
        """Return whether every connection of the given DRBD resource is connected.

        'drbdadm status' differs across DRBD versions and topologies. DRBD 8 prints 'cs:<state>' for its single
        connection, and DRBD 9 prints 'connection:<state>' for each peer whose connection is not in the default
        'Connected' state, so a resource with several peers can report one state per peer. Every reported state has to
        be 'Connected', so a connected peer cannot hide a peer that is not. The state is matched as a whole word, so
        states such as 'Unconnected' or 'Disconnecting' do not count as connected. When no connection state is printed,
        no peer has a connection problem, so the resource is considered connected when its local disk is UpToDate.

        Args:
            resource_name (str): the name of the DRBD resource to query.

        Returns:
            bool: True when every reported connection is connected, or when no connection state is reported and the local disk is UpToDate.
        """
        status_text = self.get_resource_status_text(resource_name)
        connection_states = re.findall(r"\b(?:connection|conn|cs):(\w+)", status_text)
        if connection_states:
            return all(connection_state == "connected" for connection_state in connection_states)

        return re.search(r"(?<!peer-)\b(?:disk|ds):uptodate\b", status_text) is not None
