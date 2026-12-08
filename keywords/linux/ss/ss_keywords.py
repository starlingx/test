"""Keywords for inspecting listening sockets with the 'ss' command."""

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.ss.objects.listening_socket_object import ListeningSocketObject
from keywords.network.ip_address_keywords import IPAddressKeywords


class SsKeywords(BaseKeyword):
    """Keywords for listing listening TCP sockets of a host via 'ss'."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """
        Initialize SsKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the host.
        """
        self.ssh_connection = ssh_connection

    def get_listening_sockets(self, host_name: str) -> list[ListeningSocketObject]:
        """
        Gets every listening tcp socket of the host.

        'ss' is run with sudo so that the owning process of each socket is reported, which is what
        allows the HAProxy socket to be told apart from the kube-apiserver one.

        Args:
            host_name (str): the name of the host, used for logging purposes.

        Returns:
            list[ListeningSocketObject]: one entry per listening socket, with its normalized address, port and process name.
        """
        ss_output = self.ssh_connection.send_as_sudo("ss -tlnp")
        listening_sockets = []
        for line in ss_output:
            stripped_line = line.strip()
            if not stripped_line.startswith("LISTEN"):
                continue

            columns = stripped_line.split()
            if len(columns) < 4:
                continue

            # The local endpoint column is 'address:port', where an IPv6 address is wrapped in brackets.
            address, _, port = columns[3].rpartition(":")
            if not port.isdigit():
                continue

            # The process column looks like 'users:(("haproxy",pid=1234,fd=7))'.
            process_name = ""
            if 'users:(("' in stripped_line:
                process_name = stripped_line.split('users:(("', 1)[1].split('"', 1)[0]

            listening_sockets.append(ListeningSocketObject(IPAddressKeywords.normalize_ip_address(address.strip("[]")), int(port), process_name))

        get_logger().log_info(f"{host_name} - listening sockets: {[str(listening_socket) for listening_socket in listening_sockets]}")
        return listening_sockets
