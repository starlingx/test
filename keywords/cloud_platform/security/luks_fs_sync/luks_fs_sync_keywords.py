"""Keywords for luks-fs-mgr controller data synchronization validation."""

import re
import time

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword


class LuksFsSyncKeywords(BaseKeyword):
    """Keywords for the luks-fs-mgr sync of the LUKS controller directory.

    The daemon runs on both controllers. The active controller pushes the content of the
    LUKS controller directory to the standby controller, unless the simplex flag file exists,
    in which case it skips the sync. These keywords exercise that behavior.
    """

    SERVICE_NAME = "luks-fs-mgr"
    SYNC_DIR = "/var/luks/stx/luks_fs/controller"
    SIMPLEX_FLAG = "/etc/platform/simplex"
    DAEMON_LOG = "/var/log/daemon.log"
    MSG_SIMPLEX_DETECTED = "Simplex system detected, skipping sync"
    MSG_SIMPLEX_RESUMED = "System no longer in simplex mode, resuming sync"
    MSG_FULL_SYNC = "Periodic full sync of LUKS controller data"
    SYNC_TIMEOUT = 90
    POLL_INTERVAL = 5

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the LUKS filesystem sync keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the controller to act on.
        """
        self.ssh_connection = ssh_connection

    def get_sync_file_path(self, file_name: str) -> str:
        """Get the full path of a file inside the synchronized LUKS directory.

        Args:
            file_name (str): File name without any directory part.

        Returns:
            str: Full path of the file.
        """
        return f"{self.SYNC_DIR}/{file_name}"

    def is_daemon_active(self) -> bool:
        """Check whether the luks-fs-mgr service is active.

        Returns:
            bool: True if the service is active.
        """
        output = self.ssh_connection.send(f"systemctl is-active {self.SERVICE_NAME}")  # no validation needed: a non-zero code means inactive
        return "".join(output).strip() == "active"

    def get_daemon_pid(self) -> int:
        """Get the process ID of the luks-fs-mgr daemon.

        Returns:
            int: The daemon process ID.

        Raises:
            KeywordException: If the daemon is not running.
        """
        output = self.ssh_connection.send(f"pgrep -x {self.SERVICE_NAME} | head -1")  # no validation needed: an empty output is handled below
        pid_text = "".join(output).strip()
        if not pid_text.isdigit():
            raise KeywordException(f"The {self.SERVICE_NAME} daemon is not running")
        return int(pid_text)

    def is_inotifywait_running(self) -> bool:
        """Check whether an inotifywait watches the synchronized LUKS directory.

        Returns:
            bool: True if an inotifywait process is watching the directory.
        """
        self.ssh_connection.send(f"pgrep -f 'inotifywait.*{self.SYNC_DIR}'")
        return self.ssh_connection.get_return_code() == 0

    def write_sync_file(self, file_name: str, content: str) -> None:
        """Write a small file into the synchronized LUKS directory.

        Args:
            file_name (str): File name without any directory part.
            content (str): Text to write.
        """
        file_path = self.get_sync_file_path(file_name)
        self.ssh_connection.send_as_sudo(f"sh -c \"echo '{content}' > {file_path}\"")
        self.validate_success_return_code(self.ssh_connection)

    def remove_sync_file(self, file_name: str) -> None:
        """Remove a file from the synchronized LUKS directory (no error if absent).

        Args:
            file_name (str): File name without any directory part.
        """
        self.ssh_connection.send_as_sudo(f"rm -f {self.get_sync_file_path(file_name)}")

    def sync_file_exists(self, file_name: str) -> bool:
        """Check whether a file exists in the synchronized LUKS directory.

        Args:
            file_name (str): File name without any directory part.

        Returns:
            bool: True if the file exists.
        """
        self.ssh_connection.send_as_sudo(f"test -f {self.get_sync_file_path(file_name)}")
        return self.ssh_connection.get_return_code() == 0

    def wait_for_sync_file(self, file_name: str, should_exist: bool, timeout: int = SYNC_TIMEOUT) -> None:
        """Wait until a file is present or absent in the synchronized directory.

        Args:
            file_name (str): File name without any directory part.
            should_exist (bool): True to wait for the file to appear, False to wait for it to go.
            timeout (int): Maximum time to wait, in seconds.
        """
        state = "present" if should_exist else "absent"
        validate_equals_with_retry(
            lambda: self.sync_file_exists(file_name),
            should_exist,
            f"{file_name} should become {state} in {self.SYNC_DIR}",
            timeout=timeout,
            polling_sleep_time=self.POLL_INTERVAL,
        )

    def stays_absent(self, file_name: str, observe_seconds: int) -> bool:
        """Observe for a fixed time that a file never appears in the synchronized directory.

        Args:
            file_name (str): File name without any directory part.
            observe_seconds (int): How long to observe, in seconds.

        Returns:
            bool: True if the file never appeared during the observation time.
        """
        deadline = time.time() + observe_seconds
        while time.time() < deadline:
            if self.sync_file_exists(file_name):
                get_logger().log_info(f"{file_name} appeared while it should not have")
                return False
            time.sleep(self.POLL_INTERVAL)
        return True

    def simplex_flag_exists(self) -> bool:
        """Check whether the simplex flag file exists.

        Returns:
            bool: True if the flag file exists.
        """
        self.ssh_connection.send(f"test -e {self.SIMPLEX_FLAG}")
        return self.ssh_connection.get_return_code() == 0

    def create_simplex_flag(self) -> None:
        """Create the simplex flag file, which makes the daemon skip the sync."""
        self.ssh_connection.send_as_sudo(f"touch {self.SIMPLEX_FLAG}")
        self.validate_success_return_code(self.ssh_connection)

    def remove_simplex_flag(self) -> None:
        """Remove the simplex flag file (no error if absent)."""
        self.ssh_connection.send_as_sudo(f"rm -f {self.SIMPLEX_FLAG}")

    def get_daemon_log_line_count(self, message: str) -> int:
        """Count the lines of the luks-fs-mgr daemon log that contain a message.

        The live log and the rotated logs (including compressed ones) are all read, so a line
        that was logged at daemon start is still found after the log rotates.

        Args:
            message (str): Text to look for.

        Returns:
            int: Number of matching lines.
        """
        pattern = f"{self.SERVICE_NAME}.*{message}"
        # The non-interactive channel returns only the command output. The interactive one ends with the shell
        # prompt, so the last line is never the count.
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c \"zgrep -h '{pattern}' {self.DAEMON_LOG}* 2>/dev/null | wc -l\"")
        text = "\n".join(output) if isinstance(output, list) else str(output)
        counts = re.findall(r"^\s*(\d+)\s*$", text, re.MULTILINE)
        return int(counts[-1]) if counts else 0

    def wait_for_log_message(self, message: str, baseline_count: int, timeout: int = SYNC_TIMEOUT) -> None:
        """Wait until a new daemon log line with the message appears.

        Args:
            message (str): Text to look for.
            baseline_count (int): Number of matching lines before the action under test.
            timeout (int): Maximum time to wait, in seconds.
        """
        validate_equals_with_retry(
            lambda: self.get_daemon_log_line_count(message) > baseline_count,
            True,
            f"A new '{message}' line should appear in {self.DAEMON_LOG}",
            timeout=timeout,
            polling_sleep_time=self.POLL_INTERVAL,
        )
