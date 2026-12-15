import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.process_status.object.process_info_output import ProcessInfoOutput


class ProcessInfoKeywords(BaseKeyword):
    """Keywords that read the owner, nice value, limits and environment of a running process."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the host that runs the process.
        """
        self.ssh_connection = ssh_connection

    def get_process_info(self, process_id: int, environment_variable: str) -> ProcessInfoOutput:
        """Read the properties of one process.

        Runs 'ps -o user=,ni=' and reads /proc/<pid>/limits and /proc/<pid>/environ as root. The environment
        search exits with code 1 when the variable is not set, so its return code is not validated.

        Args:
            process_id (int): Process id.
            environment_variable (str): Name of the environment variable to read.

        Returns:
            ProcessInfoOutput: Parsed process properties.
        """
        ps_output = self.ssh_connection.send(f"ps -o user=,ni= -p {process_id}")
        self.validate_success_return_code(self.ssh_connection)
        limits_output = self.ssh_connection.send_as_sudo(f"grep 'Max open files' /proc/{process_id}/limits")
        self.validate_success_return_code(self.ssh_connection)
        environment_output = self.ssh_connection.send_as_sudo(f"sh -c \"tr '\\0' '\\n' < /proc/{process_id}/environ | grep ^{shlex.quote(environment_variable)}=\"")
        return ProcessInfoOutput(ps_output, limits_output, environment_output)
