import re

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.system.health_query.objects.system_health_query_kube_upgrade_output import SystemHealthQueryKubeUpgradeOutput
from keywords.cloud_platform.system.health_query.objects.system_health_query_object import SystemHealthQueryObject
from keywords.cloud_platform.system.health_query.objects.system_health_query_output import SystemHealthQueryOutput

# Name of the health-query check that fails whenever any alarm is active.
ALARMS_CHECK_NAME = "No alarms"


class SystemHealthQueryKeywords(BaseKeyword):
    """
    System Health Query Keywords class for health-related system commands.
    """

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Initialize SystemHealthQueryKeywords.

        Args:
            ssh_connection (SSHConnection): The SSH connection object used for executing commands.
        """
        self.ssh_connection = ssh_connection

    def get_health_status(self) -> SystemHealthQueryOutput:
        """Get system health status.

        Returns:
            SystemHealthQueryOutput: Parsed health check results.
        """
        command = source_openrc("system health-query")
        output = self.ssh_connection.send(command)
        self.validate_success_return_code(self.ssh_connection)
        return SystemHealthQueryOutput(output)

    def get_kube_upgrade_health_status(self) -> SystemHealthQueryKubeUpgradeOutput:
        """Get detailed health status for Kubernetes upgrade.

        Returns:
            SystemHealthQueryKubeUpgradeOutput: Parsed health check results.
        """
        command = source_openrc("system health-query-kube-upgrade")
        output = self.ssh_connection.send(command)
        self.validate_success_return_code(self.ssh_connection)
        return SystemHealthQueryKubeUpgradeOutput(output)

    def is_system_healthy_for_kube_upgrade(self) -> bool:
        """Check if the system is healthy for Kubernetes upgrade.

        Returns:
            bool: True if system is healthy for upgrade. If not healthy, return the reason for failure.

        Raises:
            KeywordException: If system is not healthy with details of failed checks.
        """
        health_status = self.get_kube_upgrade_health_status()

        if health_status.is_all_healthy():
            return True

        raise KeywordException(f"System not healthy for kube upgrade. Failed checks: {self._get_failed_checks_details(health_status.get_failed_checks())}")

    def validate_system_healthy_for_kube_upgrade_strategy(self, alarm_restrictions: str, ignore_alarm_ids: list[str], timeout: int = 300, check_interval: int = 30) -> None:
        """Check the system is healthy for a Kubernetes upgrade strategy with the given alarm restrictions.

        Any failed health-query-kube-upgrade check other than 'No alarms' fails at once. When the
        'No alarms' check fails, every active alarm is logged and the alarms that block the strategy
        are picked out: with 'relaxed' alarm restrictions only management-affecting alarms block;
        with 'strict', or with none set ('None', for which sw-manager uses strict), every alarm
        blocks. A blocking alarm whose ID is not in 'ignore_alarm_ids' fails at once. When every
        blocking alarm is in that list, they are given 'timeout' seconds to clear, and then the
        health query runs again: with 'relaxed' restrictions only alarms that are not management
        affecting may remain; otherwise every check must pass.

        Args:
            alarm_restrictions (str): The strategy alarm restrictions: 'strict', 'relaxed' or 'None'.
            ignore_alarm_ids (list[str]): IDs of the blocking alarms to wait on instead of failing at once.
            timeout (int): Seconds to wait for the blocking alarms to clear. Defaults to 300.
            check_interval (int): Seconds between alarm checks while waiting. Defaults to 30.

        Raises:
            KeywordException: If a check other than 'No alarms' fails, a blocking alarm is not in 'ignore_alarm_ids', or the health query still fails after the wait.
            TimeoutError: If the blocking alarms do not clear within 'timeout' seconds.
        """
        health_status = self.get_kube_upgrade_health_status()
        if health_status.is_all_healthy():
            get_logger().log_info("All health-query-kube-upgrade checks passed")
            return

        failed_checks = health_status.get_failed_checks()
        alarm_list_keywords = AlarmListKeywords(self.ssh_connection)
        active_alarms = []
        # List all alarms if alarm check in health-query fails.
        if any(check.get_check_name() == ALARMS_CHECK_NAME for check in failed_checks):
            active_alarms = alarm_list_keywords.get_alarm_list(mgmt_affecting=True).get_alarms()
            for alarm in active_alarms:
                get_logger().log_info(f"Active alarm {alarm.get_alarm_id()} ({alarm.get_severity()}, management affecting: {alarm.get_mgmt_affecting()}) on {alarm.get_entity_id()}: {alarm.get_reason_text()}")

        # Fails the query immediately if any other check other than alarm check failed.
        if any(check.get_check_name() != ALARMS_CHECK_NAME for check in failed_checks):
            raise KeywordException(f"System not healthy for kube upgrade. Failed checks: {self._get_failed_checks_details(failed_checks)}")

        if alarm_restrictions == "relaxed":
            # Consider only management affecting alarms as blocking
            blocking_alarms = [alarm for alarm in active_alarms if alarm.get_mgmt_affecting()]
            # When there are no management affecting alarms, health-query passes.
            if not blocking_alarms:
                get_logger().log_info(f"No active alarm blocks a Kubernetes upgrade strategy with alarm restrictions '{alarm_restrictions}'")
                return
        else:
            # When alarm_restriction is strict or None
            blocking_alarms = active_alarms

        # Checking if Blocking alarms are in ignore alarm list
        not_ignored_alarm_ids = [alarm.get_alarm_id() for alarm in blocking_alarms if alarm.get_alarm_id() not in ignore_alarm_ids]
        if not_ignored_alarm_ids:
            raise KeywordException(f"Alarms {', '.join(not_ignored_alarm_ids)} block a Kubernetes upgrade strategy with alarm restrictions '{alarm_restrictions}' and are not in the ignore list {ignore_alarm_ids}")

        blocking_alarm_ids = ", ".join(alarm.get_alarm_id() for alarm in blocking_alarms)
        get_logger().log_info(f"Alarms {blocking_alarm_ids} block a Kubernetes upgrade strategy with alarm restrictions '{alarm_restrictions}' and are in the ignore list, waiting up to {timeout} seconds for them to clear")
        alarm_list_keywords.set_timeout_in_seconds(timeout)
        alarm_list_keywords.set_check_interval_in_seconds(check_interval)
        alarm_list_keywords.wait_for_alarms_cleared(blocking_alarms)

        # Run the health query again: an alarm or a failed check may have appeared during the wait.
        self.get_kube_upgrade_health_status()

    def _get_failed_checks_details(self, failed_checks: list[SystemHealthQueryObject]) -> str:
        """Describe failed health checks for an error message.

        Args:
            failed_checks (list[SystemHealthQueryObject]): The health checks whose status is not OK.

        Returns:
            str: One 'name: status - reason' entry per check, comma separated.
        """
        failed_details = []
        for check in failed_checks:
            detail = f"{check.get_check_name()}: {check.get_status()}"
            if check.get_reason():
                detail += f" - {check.get_reason()}"
            failed_details.append(detail)
        return ", ".join(failed_details)

    def count_blocking_health_failures(self, failed_checks: list[SystemHealthQueryObject]) -> int:
        """Count health-query-kube-upgrade failures that should block the upgrade.

        The 'No alarms' health check fails whenever any alarm is present, but its reason
        text reports how many of those alarms are management affecting (for example
        '[2] alarms found, [0] of which are management affecting ...'). A legacy
        Kubernetes upgrade tolerates non management-affecting alarms, so the alarms check
        is treated as blocking only when its management-affecting count is greater than
        zero. Every other failed health check is always blocking.

        Args:
            failed_checks (list[SystemHealthQueryObject]): SystemHealthQueryObject items whose status is not OK.

        Returns:
            int: Number of failed checks that block the Kubernetes upgrade.
        """
        blocking = 0
        for check in failed_checks:
            reason = check.get_reason() or ""
            match = re.search(r"\[(\d+)\]\s+of which are management affecting", reason)
            if match is not None:
                # This is the alarms check; block only if any alarm is management affecting.
                if int(match.group(1)) > 0:
                    get_logger().log_info(f"Blocking health failure (management-affecting alarms): {check.get_check_name()}: {check.get_status()} - {reason}")
                    blocking += 1
                else:
                    get_logger().log_info(f"Ignoring non management-affecting alarms for kube upgrade: {check.get_check_name()}: {reason}")
            else:
                get_logger().log_info(f"Blocking health failure: {check.get_check_name()}: {check.get_status()} - {reason}")
                blocking += 1
        return blocking
