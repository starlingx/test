import datetime
import time
from typing import Any, Callable

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.threading.thread_manager import ThreadManager
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.server.power_keywords import PowerKeywords

# Time the whole system stays powered off. Once every chassis is off there is nothing reachable to
# poll, so the outage is held for a fixed time (60 s).
DEFAULT_OUTAGE_HOLD_SECONDS = 60
CHASSIS_STATE_TIMEOUT_SECONDS = 300
CHASSIS_STATE_POLL_SECONDS = 5
# A BMC can briefly refuse a new IPMI session ("Unable to establish IPMI v2 / RMCP+ session"), for
# example right after a power transition. Each power command is retried before it counts as failed.
POWER_COMMAND_ATTEMPTS = 4
POWER_COMMAND_RETRY_SECONDS = 10
CONTROLLER_TIME_COMMAND = "date +%Y-%m-%dT%H:%M:%S.%3N"
CONTROLLER_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"


class MultiHostPowerKeywords(BaseKeyword):
    """Keywords that power a set of hosts off and on together at their BMCs, for example to simulate a power outage.

    Works for any list of hosts (all hosts for a dead office recovery, or only the controllers). The power
    commands run from the automation runner (PowerKeywords *_from_localhost), because the SSH session to the
    controller is gone once the controllers are powered off.
    """

    def __init__(self, ssh_connection: SSHConnection, outage_hold_seconds: int = DEFAULT_OUTAGE_HOLD_SECONDS):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
            outage_hold_seconds (int): Seconds to keep all hosts powered off.
        """
        self.ssh_connection = ssh_connection
        self.outage_hold_seconds = outage_hold_seconds
        self.power_keywords = PowerKeywords(ssh_connection)

    def validate_bmc_reachable(self, host_names: list[str]) -> None:
        """Check that the runner can reach the BMC of every host, before anything is powered off.

        Args:
            host_names (list[str]): Names of the hosts, all expected to be powered on.

        Raises:
            KeywordException: If the BMC of any host is unreachable or does not report the chassis as on.
        """
        chassis_on = self._run_in_parallel(self.power_keywords.is_chassis_power_on_from_localhost, host_names)
        unreachable_hosts = [host_name for host_name in host_names if not chassis_on[host_name]]
        if unreachable_hosts:
            raise KeywordException(f"The BMC of {unreachable_hosts} is unreachable from the automation runner or does not report the chassis as on. No host was powered off.")

    def power_off_all_hosts(self, host_names: list[str]) -> datetime.datetime:
        """Power off all hosts in parallel, confirm each chassis is off, then hold the outage.

        If the power-off fails for some hosts, the hosts that did go off are powered back on before the
        failure is raised, so the lab is not left half down.

        Args:
            host_names (list[str]): Names of the hosts to power off.

        Returns:
            datetime.datetime: Time just before the power-off was issued, read from the active controller
            clock so that it can be compared with mtcAgent.log timestamps.

        Raises:
            KeywordException: If the power-off command fails for any host.
            TimeoutError: If a chassis does not report off in time.
        """
        power_off_time = self._get_controller_time()
        get_logger().log_info(f"Powering off {host_names}, reference time on the controller clock is {power_off_time}")

        return_codes = self._run_in_parallel(self._power_off_host, host_names)
        failed_hosts = [host_name for host_name in host_names if return_codes[host_name] != 0]
        if failed_hosts:
            powered_off_hosts = [host_name for host_name in host_names if host_name not in failed_hosts]
            get_logger().log_error(f"Power-off failed for {failed_hosts}, powering back on {powered_off_hosts}")
            if powered_off_hosts:
                self._run_in_parallel(self._power_on_host, powered_off_hosts)
            raise KeywordException(f"Power-off failed for {failed_hosts}. Hosts that went off were powered back on: {powered_off_hosts}")

        for host_name in host_names:
            validate_equals_with_retry(
                lambda host=host_name: self.power_keywords.is_chassis_power_off_from_localhost(host),
                True,
                f"Chassis power of {host_name} reports off",
                timeout=CHASSIS_STATE_TIMEOUT_SECONDS,
                polling_sleep_time=CHASSIS_STATE_POLL_SECONDS,
            )

        get_logger().log_info(f"All hosts are off, holding the outage for {self.outage_hold_seconds}s")
        time.sleep(self.outage_hold_seconds)
        return power_off_time

    def power_on_all_hosts(self, host_names: list[str]) -> None:
        """Power on all hosts in parallel and confirm each chassis is on.

        Args:
            host_names (list[str]): Names of the hosts to power on.

        Raises:
            KeywordException: If the power-on command fails for any host.
            TimeoutError: If a chassis does not report on in time.
        """
        return_codes = self._run_in_parallel(self._power_on_host, host_names)
        failed_hosts = [host_name for host_name in host_names if return_codes[host_name] != 0]
        if failed_hosts:
            raise KeywordException(f"Power-on failed for {failed_hosts}")

        for host_name in host_names:
            validate_equals_with_retry(
                lambda host=host_name: self.power_keywords.is_chassis_power_on_from_localhost(host),
                True,
                f"Chassis power of {host_name} reports on",
                timeout=CHASSIS_STATE_TIMEOUT_SECONDS,
                polling_sleep_time=CHASSIS_STATE_POLL_SECONDS,
            )

    def power_on_hosts_left_off(self, host_names: list[str]) -> None:
        """Power on every host whose chassis is not reported on. Safe to call when nothing is off.

        Used as teardown so a failed test does not leave the lab powered off. Failures are logged, not raised,
        so the remaining teardown still runs.

        Args:
            host_names (list[str]): Names of the hosts to check.
        """
        chassis_on = self._run_in_parallel(self.power_keywords.is_chassis_power_on_from_localhost, host_names)
        hosts_not_on = [host_name for host_name in host_names if not chassis_on[host_name]]
        if not hosts_not_on:
            get_logger().log_info("All chassis report on, nothing to restore")
            return
        get_logger().log_info(f"Powering on hosts not reported on: {hosts_not_on}")
        return_codes = self._run_in_parallel(self._power_on_host, hosts_not_on)
        failed_hosts = [host_name for host_name in hosts_not_on if return_codes[host_name] != 0]
        if failed_hosts:
            get_logger().log_error(f"Teardown could not power on {failed_hosts}, they may still be off")
        # Poll instead of raising, so a host that stays off is reported without stopping the remaining teardown.
        still_off = hosts_not_on
        deadline = time.time() + CHASSIS_STATE_TIMEOUT_SECONDS
        while still_off and time.time() < deadline:
            chassis_on_after = self._run_in_parallel(self.power_keywords.is_chassis_power_on_from_localhost, still_off)
            still_off = [host_name for host_name in still_off if not chassis_on_after[host_name]]
            if still_off:
                time.sleep(CHASSIS_STATE_POLL_SECONDS)
        if still_off:
            get_logger().log_error(f"Chassis of {still_off} is still not reported on after the power-on command")

    def _power_off_host(self, host_name: str) -> int:
        """Power off one host through its BMC, retrying if the BMC refuses the session.

        Args:
            host_name (str): Name of the host.

        Returns:
            int: ipmitool return code of the last attempt, 0 on success.
        """
        return self._run_power_command_with_retry(host_name, "off", self.power_keywords.power_off_from_localhost)

    def _power_on_host(self, host_name: str) -> int:
        """Power on one host through its BMC, retrying if the BMC refuses the session.

        Args:
            host_name (str): Name of the host.

        Returns:
            int: ipmitool return code of the last attempt, 0 on success.
        """
        return self._run_power_command_with_retry(host_name, "on", self.power_keywords.power_on_from_localhost)

    def _run_power_command_with_retry(self, host_name: str, action: str, power_command: Callable[..., int]) -> int:
        """Run a BMC power command up to POWER_COMMAND_ATTEMPTS times.

        Args:
            host_name (str): Name of the host.
            action (str): "on" or "off", for logging.
            power_command (Callable[..., int]): PowerKeywords *_from_localhost method to call.

        Returns:
            int: ipmitool return code of the last attempt, 0 on success.
        """
        return_code = 1
        for attempt in range(1, POWER_COMMAND_ATTEMPTS + 1):
            return_code = power_command(host_name, ignore_error=True)
            if return_code == 0:
                return 0
            if attempt < POWER_COMMAND_ATTEMPTS:
                get_logger().log_warning(f"Power {action} of {host_name} failed (rc={return_code}), attempt {attempt}/{POWER_COMMAND_ATTEMPTS}, retrying in {POWER_COMMAND_RETRY_SECONDS}s")
                time.sleep(POWER_COMMAND_RETRY_SECONDS)
        get_logger().log_error(f"Power {action} of {host_name} failed after {POWER_COMMAND_ATTEMPTS} attempts (rc={return_code})")
        return return_code

    def _get_controller_time(self) -> datetime.datetime:
        """Read the current time on the active controller.

        Returns:
            datetime.datetime: Controller time, in the same clock and time zone as mtcAgent.log.
        """
        output = self.ssh_connection.send(CONTROLLER_TIME_COMMAND)
        self.validate_success_return_code(self.ssh_connection)
        controller_time = "".join(output).strip() if not isinstance(output, str) else output.strip()
        return datetime.datetime.strptime(controller_time, CONTROLLER_TIME_FORMAT)

    def _run_in_parallel(self, function: Callable[[str], Any], host_names: list[str]) -> dict[str, Any]:
        """Run a function for each host in its own thread and wait for all of them.

        Args:
            function (Callable[[str], Any]): Function taking the host name.
            host_names (list[str]): Names of the hosts.

        Returns:
            dict[str, Any]: Result of the function per host name.
        """
        thread_manager = ThreadManager()
        for host_name in host_names:
            thread_manager.start_thread(host_name, function, host_name)
        return thread_manager.join_all_threads()
