from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.linux.containerd.objects.containerd_config_output import ContainerdConfigOutput

CONTAINERD_CONFIG_PATH = "/etc/containerd/config.toml"


class ContainerdConfigKeywords(BaseKeyword):
    """
    Keywords for reading the containerd configuration of a host
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection to the host
        """
        self.ssh_connection = ssh_connection

    def get_sandbox_image(self) -> str:
        """
        Gets the sandbox image of the host

        containerd starts the sandbox image for every pod, so the image is always present on a host that runs pods
        and a pod that uses it starts without pulling an image. The configuration is read through sudo, because it
        is only readable by root.

        Returns:
            str: the sandbox image reference
        """
        config_lines = FileKeywords(self.ssh_connection).read_file_with_sudo(CONTAINERD_CONFIG_PATH)
        return ContainerdConfigOutput(config_lines).get_sandbox_image()
