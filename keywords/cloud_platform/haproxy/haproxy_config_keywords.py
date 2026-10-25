from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.haproxy.objects.haproxy_config_output import HaproxyConfigOutput
from keywords.files.file_keywords import FileKeywords

HAPROXY_CONFIG_PATH = "/etc/haproxy/haproxy.cfg"


class HaproxyConfigKeywords(BaseKeyword):
    """
    Class for keywords that read the HAProxy configuration
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection to a controller
        """
        self.ssh_connection = ssh_connection

    def get_config(self, config_path: str = HAPROXY_CONFIG_PATH) -> HaproxyConfigOutput:
        """
        Reads and parses the HAProxy configuration

        Args:
            config_path (str): the path of the HAProxy configuration file

        Returns:
            HaproxyConfigOutput: the parsed configuration
        """
        return HaproxyConfigOutput(FileKeywords(self.ssh_connection).read_file_with_sudo(config_path))
