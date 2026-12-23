"""Software metapackage list keywords."""

from framework.logging.automation_logger import get_logger
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.upgrade.objects.software_metapackage_list_output import SoftwareMetapackageListOutput


class SoftwareMetapackageListKeywords(BaseKeyword):
    """Keywords for the 'software metapackage list' command.

    Attributes:
        ssh_connection: An instance of an SSH connection.
    """

    def __init__(self, ssh_connection):
        """Initialize the keywords class.

        Args:
            ssh_connection: An instance of an SSH connection.
        """
        self.ssh_connection = ssh_connection

    def get_software_metapackage_list(self) -> SoftwareMetapackageListOutput:
        """Get the software metapackage list for all releases.

        If the command fails, the returned output is empty.

        Returns:
            SoftwareMetapackageListOutput: Parsed metapackage list output.
        """
        cmd = "software metapackage list --a"
        output = self.ssh_connection.send(source_openrc(cmd))
        get_logger().log_info(f"Return code of '{cmd}': {self.ssh_connection.get_return_code()}")
        return SoftwareMetapackageListOutput(output)

    def get_software_metapackage_list_pud(self) -> SoftwareMetapackageListOutput:
        """Get the software metapackage list for the pre-upgrade deploy (PUD).

        If the command fails, the returned output is empty.

        Returns:
            SoftwareMetapackageListOutput: Parsed metapackage list output.
        """
        cmd = "software metapackage list --pre-upgrade-deploy"
        output = self.ssh_connection.send(source_openrc(cmd))
        get_logger().log_info(f"Return code of '{cmd}': {self.ssh_connection.get_return_code()}")
        return SoftwareMetapackageListOutput(output)
