"""Keywords to read the nfv-vim log."""

import re
import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.nfv.objects.nfv_vim_instance_log_output import NfvVimInstanceLogOutput

# nfv-vim runs on the active controller and logs there.
NFV_VIM_LOG_PATH = "/var/log/nfv-vim.log"

# Instance names are put in a sed address as-is, so they are limited to
# characters that are not sed or shell metacharacters.
_INSTANCE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


class NfvVimLogKeywords(BaseKeyword):
    """Keywords to read the nfv-vim log on the active controller."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Initialize NfvVimLogKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def get_instance_log(self, instance_name: str) -> NfvVimInstanceLogOutput:
        """Get the nfv-vim log lines that name an instance.

        Use a unique instance name: every line that contains it is returned.

        Args:
            instance_name (str): Instance name as nfv-vim logs it (the server name).

        Returns:
            NfvVimInstanceLogOutput: The lines, with the recovery decisions nfv-vim logged.

        Raises:
            ValueError: If the name has characters outside [A-Za-z0-9_-].
        """
        if not _INSTANCE_NAME_PATTERN.match(instance_name):
            raise ValueError(f"Instance name '{instance_name}' must match {_INSTANCE_NAME_PATTERN.pattern}")
        # sed prints the matching lines and, unlike grep, exits 0 when none match.
        output = self.ssh_connection.send_as_sudo(f"sed -n {shlex.quote('/' + instance_name + '/p')} {NFV_VIM_LOG_PATH}")
        self.validate_success_return_code(self.ssh_connection)
        return NfvVimInstanceLogOutput(output, instance_name)
