"""Keywords for controlling the fixed etcd member of a controller."""

import re

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.systemctl.systemctl_show_keywords import SystemCTLShowKeywords

ETCD_FIXED_SERVICE_NAME = "etcd-fixed.service"
# The process monitor (pmond) restarts etcd-fixed a few seconds after it stops, so a member is stopped and started through
# pmond. 'pmon-stop' makes pmond stop monitoring the process and kill it, and 'pmon-start' makes pmond start it again and
# resume monitoring. pmond ignores 'pmon-start' when the process is already running.
ETCD_FIXED_PMON_PROCESS_NAME = "etcd-fixed"
PMON_STOP_COMMAND = "/usr/local/sbin/pmon-stop"
PMON_START_COMMAND = "/usr/local/sbin/pmon-start"
# SSHConnectionManager appends '_<timestamp>' to the name of a connection when that name is already in use.
CONNECTION_NAME_SUFFIX_PATTERN = re.compile(r"_\d+(\.\d+)?$")


class EtcdFixedMemberKeywords(BaseKeyword):
    """
    Keywords for starting, stopping and killing the fixed etcd member of one controller

    Each controller runs a single 'etcd-fixed.service', which is the fixed member of that controller, so the keywords
    act on the member of the controller that the ssh connection points to. The controller that hosts a given fixed
    member is found with EtcdMemberListOutput.get_fixed_member_host_name.
    """

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """
        Initialize EtcdFixedMemberKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the controller that hosts the fixed member.
        """
        self.ssh_connection = ssh_connection

    def _get_host_name(self) -> str:
        """
        Gets the name of the controller that the ssh connection points to, for the log messages.

        Returns:
            str: the connection name without the timestamp suffix that a reused connection name gets.
        """
        return CONNECTION_NAME_SUFFIX_PATTERN.sub("", self.ssh_connection.get_name())

    def stop_fixed_member(self) -> None:
        """
        Stops the fixed etcd member and keeps it stopped until start_fixed_member is called.

        pmond is asked to stop monitoring the process first, because it would otherwise restart the member a few
        seconds after it stops. pmond kills the process when it stops monitoring it, and systemd would then restart
        the service on its own, so the service is also stopped through systemd. pmond starts the member again on its
        own 30 minutes after the stop request, so a member that a failed test leaves stopped does not stay down.
        """
        get_logger().log_info(f"Stopping {ETCD_FIXED_SERVICE_NAME} on {self._get_host_name()} through pmond and systemd")
        self.ssh_connection.send_as_sudo(f"{PMON_STOP_COMMAND} {ETCD_FIXED_PMON_PROCESS_NAME}")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send_as_sudo(f"systemctl stop {ETCD_FIXED_SERVICE_NAME}")
        self.validate_success_return_code(self.ssh_connection)

    def start_fixed_member(self) -> None:
        """
        Starts the fixed etcd member through pmond, which also resumes monitoring it.

        pmond ignores the request when the member is already running, so it is safe to call from a teardown that
        runs whether or not the member was stopped.
        """
        get_logger().log_info(f"Starting {ETCD_FIXED_PMON_PROCESS_NAME} on {self._get_host_name()} through pmond")
        self.ssh_connection.send_as_sudo(f"{PMON_START_COMMAND} {ETCD_FIXED_PMON_PROCESS_NAME}")
        self.validate_success_return_code(self.ssh_connection)

    def get_fixed_member_pid(self) -> str:
        """
        Gets the process id of the fixed etcd member.

        Returns:
            str: the main process id of etcd-fixed.service, or "0" when the service is not running.

        Raises:
            KeywordException: if the process id cannot be read from the systemctl output.
        """
        process_id = SystemCTLShowKeywords(self.ssh_connection).get_property(ETCD_FIXED_SERVICE_NAME, "MainPID")
        self.validate_success_return_code(self.ssh_connection)
        if not process_id.isdigit():
            raise KeywordException(f"Could not read the main process id of {ETCD_FIXED_SERVICE_NAME} on {self._get_host_name()}, systemctl returned: {process_id}")
        get_logger().log_info(f"{ETCD_FIXED_SERVICE_NAME} on {self._get_host_name()} has main process id {process_id}")
        return process_id

    def kill_fixed_member(self) -> None:
        """
        Kills the process of the fixed etcd member with SIGKILL.

        Only the main process of etcd-fixed.service is signalled, so the floating etcd member that runs
        on the active controller is not touched. The service is configured with Restart=on-failure, so
        systemd starts the member again on its own.
        """
        get_logger().log_info(f"Killing {ETCD_FIXED_SERVICE_NAME} on {self._get_host_name()} with SIGKILL")
        self.ssh_connection.send_as_sudo(f"systemctl kill --kill-whom=main --signal=SIGKILL {ETCD_FIXED_SERVICE_NAME}")
        self.validate_success_return_code(self.ssh_connection)
