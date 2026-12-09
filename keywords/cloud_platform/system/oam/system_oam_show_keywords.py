from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.oam.objects.system_oam_show_object import SystemOamShowObject
from keywords.cloud_platform.system.oam.objects.system_oam_show_output import SystemOamShowOutput


class SystemOamShowKeywords(BaseKeyword):
    """
    Class for System Oam Keywords
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): The SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def oam_show(self) -> SystemOamShowObject:
        """
        Keyword for system oam show command

        Returns:
            SystemOamShowObject: The OAM network object.
        """
        # On a freshly installed or busy controller the system CLI can take longer than the default
        # 60s command timeout. A timeout re-sends the command without stopping the first one, which
        # adds load and keeps the retries timing out.
        output = self.ssh_connection.send(source_openrc("system oam-show"), command_timeout=300)
        self.validate_success_return_code(self.ssh_connection)
        system_host_output = SystemOamShowOutput(output)

        return system_host_output.system_oam_show_object
