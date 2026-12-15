import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_errors_output import DcManagerSubcloudErrorsOutput


class DcManagerSubcloudErrorsKeywords(BaseKeyword):
    """Keywords related to the 'dcmanager subcloud errors' command."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the system controller.
        """
        self.ssh_connection = ssh_connection

    def get_dcmanager_subcloud_errors(self, subcloud_name: str) -> DcManagerSubcloudErrorsOutput:
        """Get the error recorded for the last failed operation of a subcloud.

        Runs: dcmanager subcloud errors <subcloud name>

        Args:
            subcloud_name (str): Name of the subcloud.

        Returns:
            DcManagerSubcloudErrorsOutput: The parsed output of the command.
        """
        output = self.ssh_connection.send(source_openrc(f"dcmanager subcloud errors {shlex.quote(subcloud_name)}"))
        self.validate_success_return_code(self.ssh_connection)
        return DcManagerSubcloudErrorsOutput(output)
