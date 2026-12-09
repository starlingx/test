"""Keywords for reading the HAProxy configuration."""

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.linux.haproxy.object.haproxy_config_output import HaproxyConfigOutput

HAPROXY_CONFIG_PATH = "/etc/haproxy/haproxy.cfg"


class HaproxyConfigKeywords(BaseKeyword):
    """Keywords for the HAProxy configuration file."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_haproxy_config(self) -> HaproxyConfigOutput:
        """Read and parse the HAProxy configuration.

        Returns:
            HaproxyConfigOutput: Parsed backend servers.
        """
        output = FileKeywords(self.ssh_connection).read_file_with_sudo(HAPROXY_CONFIG_PATH)
        self.validate_success_return_code(self.ssh_connection)
        return HaproxyConfigOutput(output)
