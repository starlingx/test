import time

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords


class SystemHostRebootKeywords(BaseKeyword):
    """
    System Host Reboot Keywords
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection
        """
        self.ssh_connection = ssh_connection

    def host_reboot(self, host_name: str) -> bool:
        """
        Does a swact action.

        Args:
            host_name (str): the host to reboot

        Returns:
            bool: true if successful

        """
        # check that host is locked before attempting reboot
        host_value = SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_host(host_name)
        if not (host_value.get_availability() == "online" and host_value.get_administrative() == "locked" and host_value.get_operational() == "disabled"):
            raise KeywordException("Host must be in locked state before running reboot")

        pre_uptime_of_host = SystemHostListKeywords(self.ssh_connection).get_uptime(host_name)

        self.ssh_connection.send(source_openrc(f"system host-reboot {host_name}"))
        self.validate_success_return_code(self.ssh_connection)

        is_reboot_success = self.wait_for_reboot(host_name, pre_uptime_of_host)
        if not is_reboot_success:
            raise KeywordException(f"Reboot of {host_name} was not successful")
        return True

    def wait_for_reboot(
        self,
        host_name: str,
        prev_uptime: int,
        reboot_timeout: int = 1800,
    ) -> bool:
        """
        Waits for the swact action to complete by ensuring the controllers switch active -> standby and standby -> active

        Args:
            host_name (str): host name that is rebooted
            prev_uptime (int): the uptime before the reboot
            reboot_timeout (int):

        Returns:
            bool: True if reboot completes in given time

        """
        timeout = time.time() + reboot_timeout
        refresh_time = 5

        while time.time() < timeout:
            try:
                host_value = SystemHostListKeywords(self.ssh_connection).get_system_host_list().get_host(host_name)
                current_uptime = SystemHostListKeywords(self.ssh_connection).get_uptime(host_name)
                if host_value.get_availability() == "online" and host_value.get_administrative() == "locked" and host_value.get_operational() == "disabled" and 0 < current_uptime < prev_uptime:
                    return True
            except Exception:
                get_logger().log_info(f"Found an exception when running system host list command. " f"Trying again after {refresh_time} seconds")

            time.sleep(refresh_time)

        return False

    def wait_for_force_reboot(
        self,
        host_name: str,
        prev_uptime: int,
        reboot_timeout: int = 1800,
    ) -> bool:
        """
        Waits for the forced reboot action to complete by ensuring the rebooted host becomes online, available and enabled.

        Args:
            host_name (str): host name that is force rebooted
            prev_uptime (int): the uptime before the forced reboot
            reboot_timeout (int): the reboot timeout

        Returns:
            bool: True if reboot is successful
        """
        timeout = time.time() + reboot_timeout
        refresh_time = 5

        while time.time() < timeout:
            try:
                if self.is_host_rebooted_and_available(host_name, prev_uptime):
                    return True
            except Exception:
                get_logger().log_info(f"Found an exception when running system host list command. " f"Trying again after {refresh_time} seconds")

            time.sleep(refresh_time)

        return False

    def is_host_rebooted_and_available(self, host_name: str, prev_uptime: int) -> bool:
        """
        Check once whether a host rebooted (uptime reset) and is back unlocked/enabled/available.

        Returns False until the host uptime drops below prev_uptime, so a host that has not rebooted yet is not reported as rebooted.

        Args:
            host_name (str): the host that was rebooted.
            prev_uptime (int): the host uptime in seconds captured before the reboot.

        Returns:
            bool: True if the host uptime is lower than prev_uptime and the host is unlocked, enabled and available; False otherwise.
        """
        system_host_list_keywords = SystemHostListKeywords(self.ssh_connection)
        host_value = system_host_list_keywords.get_system_host_list().get_host(host_name)
        current_uptime = system_host_list_keywords.get_uptime(host_name)

        return host_value.get_availability() == "available" and host_value.get_administrative() == "unlocked" and host_value.get_operational() == "enabled" and current_uptime < prev_uptime

    def host_force_reboot(self) -> None:
        """Force reboot the host using sudo reboot -f.

        Sends the reboot command via the class SSH connection.
        Initialize this class with the SSH connection to the target host.
        """
        get_logger().log_info("Force rebooting host")
        self.ssh_connection.send_as_sudo("reboot -f")

    def host_graceful_reboot(self) -> None:
        """Gracefully reboot the host using sudo reboot.

        Sends the graceful reboot command via the class SSH connection.
        Initialize this class with the SSH connection to the target host.
        """
        get_logger().log_info("Gracefully rebooting host")
        self.ssh_connection.send_as_sudo("reboot")

    def host_force_reboot_no_wait(self) -> None:
        """Fire ``sudo reboot -f`` without waiting for a command response.

        ``reboot -f`` tears down the SSH session immediately, so the usual
        send/read-and-reconnect flow would block for the full reconnect window
        retrying against a host that is intentionally going down. This issues
        the reboot with a short timeout and swallows the expected disconnect so
        callers can proceed to detect the host going offline.

        The reboot is sent through ``send_as_sudo_non_interactive`` rather than
        the interactive ``send_as_sudo``. The interactive path drives an
        ``invoke_shell`` prompt loop that waits for the ``@`` prompt to return;
        since ``reboot -f`` kills the host, that prompt never comes back and the
        worker thread stays alive after the command timeout (the ThreadPool does
        not kill timed-out threads). That orphaned thread later resumes on a
        reconnect and re-sends ``reboot -f``. The non-interactive path uses
        ``exec_command``, which ends cleanly when the channel closes.

        Initialize this class with an SSH connection to the TARGET host.
        """
        get_logger().log_info("Force rebooting host (fire-and-forget)")
        try:
            self.ssh_connection.send_as_sudo_non_interactive("reboot -f", command_timeout=10, reconnect_timeout=1)
        except Exception as e:
            # The connection dropping as the host reboots is expected.
            get_logger().log_info(f"Reboot command connection closed as expected: {e}")

    def host_force_reboot_no_wait_non_interactive(self) -> None:
        """Fire ``sudo reboot -f`` once over a non-interactive channel, without waiting.

        Use this instead of ``host_force_reboot_no_wait`` when the connection goes
        through the floating OAM IP and the target is the active controller.
        ``send_as_sudo`` retries internally and can reconnect through the floating IP
        to the new active controller and reboot it as well. The non-interactive
        variant is a single send() that honours ``reconnect_timeout``, so it gives
        up as soon as the connection drops.

        Initialize this class with an SSH connection to the host to reboot.
        """
        get_logger().log_info("Force rebooting host (fire-and-forget, non-interactive)")
        try:
            self.ssh_connection.send_as_sudo_non_interactive("reboot -f", command_timeout=10, reconnect_timeout=1)
        except Exception as e:
            # The connection dropping as the host reboots is expected.
            get_logger().log_info(f"Reboot command connection closed as expected: {e}")

    def host_graceful_reboot_no_wait(self) -> None:
        """Fire ``sudo reboot`` without waiting for the reconnect.

        Sends the reboot with a short timeout so the caller can proceed to detect the host going offline.
        Initialize this class with an SSH connection to the TARGET host.
        """
        get_logger().log_info("Gracefully rebooting host (fire-and-forget)")
        self.ssh_connection.send_as_sudo("reboot", command_timeout=10, reconnect_timeout=1)

    def host_graceful_reboot_no_wait_non_interactive(self) -> None:
        """Fire a graceful ``sudo reboot`` once over a non-interactive channel, without waiting.

        Use this instead of ``host_graceful_reboot_no_wait`` when a reconnect must not send the reboot again.
        ``send_as_sudo`` can replay the command after the connection drops; the non-interactive
        variant is a single send that gives up as soon as the connection drops.
        Initialize this class with an SSH connection to the TARGET host.
        """
        get_logger().log_info("Gracefully rebooting host (fire-and-forget, non-interactive)")
        try:
            self.ssh_connection.send_as_sudo_non_interactive("reboot", command_timeout=10, reconnect_timeout=1)
        except Exception as e:
            # The connection dropping as the host reboots is expected.
            get_logger().log_info(f"Reboot command connection closed as expected: {e}")
