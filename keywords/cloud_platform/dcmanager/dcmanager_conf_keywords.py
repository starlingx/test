import shlex
from configparser import ConfigParser
from typing import Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals
from keywords.base_keyword import BaseKeyword

DCMANAGER_CONF_PATH = "/etc/dcmanager/dcmanager.conf"
PLAYBOOK_TIMEOUT_OPTION = "playbook_timeout"
# Used only to edit the file in place with sed, which keeps comments and ordering intact.
# Reading goes through ConfigParser.
PLAYBOOK_TIMEOUT_LINE_REGEX = r"^[[:space:]]*playbook_timeout[[:space:]]*="
DEFAULT_SECTION_REGEX = r"^\[DEFAULT\]"


class DcManagerConfKeywords(BaseKeyword):
    """Keywords to read and edit options of the dcmanager configuration file on a system controller.

    The 'playbook_timeout' option lives in the [DEFAULT] section of dcmanager.conf and
    is read by dcmanager-manager at startup, so a change only takes effect after the
    service is restarted. Restarting is intentionally not done here; see
    DcManagerPlaybookTimeoutKeywords.
    """

    def __init__(self, ssh_connection: SSHConnection, conf_path: str = DCMANAGER_CONF_PATH):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active system controller.
            conf_path (str): Absolute path of the dcmanager configuration file.
        """
        self.ssh_connection = ssh_connection
        self.conf_path = conf_path

    def get_playbook_timeout(self) -> Optional[int]:
        """Get the playbook_timeout configured in the dcmanager configuration file.

        Returns:
            Optional[int]: The configured value in seconds, or None when the option is not set
            (dcmanager then uses its built-in default).
        """
        config = self._read_config()
        raw_value = config.get("DEFAULT", PLAYBOOK_TIMEOUT_OPTION, fallback=None)
        if raw_value is None:
            return None
        return int(raw_value.strip())

    def set_playbook_timeout(self, timeout_seconds: int) -> None:
        """Set playbook_timeout in the [DEFAULT] section of the dcmanager configuration file.

        Replaces the option when it is already present and adds it right after the
        [DEFAULT] header otherwise. A restart of dcmanager-manager is needed for the
        new value to take effect.

        Args:
            timeout_seconds (int): The playbook timeout, in seconds. Must be greater than zero.

        Raises:
            KeywordException: If the value is not positive, the [DEFAULT] section is missing, or the value was not applied.
        """
        if timeout_seconds <= 0:
            raise KeywordException(f"playbook_timeout must be greater than zero, got {timeout_seconds}")
        get_logger().log_info(f"Setting {PLAYBOOK_TIMEOUT_OPTION} to {timeout_seconds} in {self.conf_path}")
        if self.get_playbook_timeout() is not None:
            sed_expression = f"s/{PLAYBOOK_TIMEOUT_LINE_REGEX}.*/{PLAYBOOK_TIMEOUT_OPTION} = {timeout_seconds}/"
        else:
            self._validate_default_section_present()
            sed_expression = f"/{DEFAULT_SECTION_REGEX}/a {PLAYBOOK_TIMEOUT_OPTION} = {timeout_seconds}"
        self.ssh_connection.send_as_sudo_non_interactive(f"sed -i -E {shlex.quote(sed_expression)} {shlex.quote(self.conf_path)}")
        self.validate_success_return_code(self.ssh_connection)
        validate_equals(self.get_playbook_timeout(), timeout_seconds, f"{PLAYBOOK_TIMEOUT_OPTION} was applied to {self.conf_path}")

    def remove_playbook_timeout(self) -> None:
        """Remove the playbook_timeout option so dcmanager falls back to its built-in default.

        A restart of dcmanager-manager is needed for the change to take effect.
        """
        get_logger().log_info(f"Removing {PLAYBOOK_TIMEOUT_OPTION} from {self.conf_path}")
        sed_expression = f"/{PLAYBOOK_TIMEOUT_LINE_REGEX}/d"
        self.ssh_connection.send_as_sudo_non_interactive(f"sed -i -E {shlex.quote(sed_expression)} {shlex.quote(self.conf_path)}")
        self.validate_success_return_code(self.ssh_connection)
        validate_equals(self.get_playbook_timeout(), None, f"{PLAYBOOK_TIMEOUT_OPTION} was removed from {self.conf_path}")

    def restore_playbook_timeout(self, original_timeout_seconds: Optional[int]) -> None:
        """Put playbook_timeout back to a value previously read with get_playbook_timeout.

        Args:
            original_timeout_seconds (Optional[int]): The value to restore. None removes the option.
        """
        if original_timeout_seconds is None:
            self.remove_playbook_timeout()
        else:
            self.set_playbook_timeout(original_timeout_seconds)

    def _read_config(self) -> ConfigParser:
        """Read and parse the dcmanager configuration file.

        The file is root-only, so it is read with sudo and parsed locally. Interpolation
        is disabled because oslo.config values may contain '%'.

        Returns:
            ConfigParser: The parsed configuration.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"cat {shlex.quote(self.conf_path)}")
        self.validate_success_return_code(self.ssh_connection)
        config = ConfigParser(interpolation=None, strict=False)
        config.read_string("".join(output) if isinstance(output, str) else "\n".join(line.rstrip("\r\n") for line in output))
        return config

    def _validate_default_section_present(self) -> None:
        """Validate that the configuration file has a [DEFAULT] section to hold new options.

        Raises:
            KeywordException: If the [DEFAULT] header is not found.
        """
        grep_command = f"grep -c -E {shlex.quote(DEFAULT_SECTION_REGEX)} {shlex.quote(self.conf_path)} || true"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(grep_command)}")
        header_count = next((int(line.strip()) for line in output if line.strip().isdigit()), 0)
        if header_count == 0:
            raise KeywordException(f"No [DEFAULT] section found in {self.conf_path}; cannot add {PLAYBOOK_TIMEOUT_OPTION}")
