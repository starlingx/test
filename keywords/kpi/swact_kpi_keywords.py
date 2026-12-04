import datetime
import re
from typing import List, Optional

from pytest import FixtureRequest

from config.configuration_manager import ConfigurationManager
from framework.database.objects.kpi import Kpi
from framework.database.objects.kpi_measure import KpiMeasure
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than_or_equal
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.kpi.kpi_recorder_keywords import KpiRecorderKeywords
from keywords.system_test.kpi_extractor import KpiExtractor

CONFIG_OUT_OF_DATE_ALARM_ID = "250.001"
SM_CUSTOMER_LOG_PATH = "/var/log/sm-customer.log"
ALARM_CLEAR_TIMEOUT = 60  # Config out-of-date alarm cleared after lock/unlock
STANDBY_READY_TIMEOUT = 1800  # Standby services and DRBD in sync after an unlock or reboot
LOG_CLOCK_TOLERANCE = datetime.timedelta(seconds=5)  # Allowed clock difference between the two controllers

# Alarms raised while the standby controller cannot take over yet.
SERVICE_GROUP_STATE_ALARM_ID = "400.001"
SERVICE_GROUP_REDUNDANCY_ALARM_ID = "400.002"


class SwactKpiKeywords(BaseKeyword):
    """Helpers for the swact KPI tests."""

    def wait_for_standby_task_clear(self, standby_name: str, timeout: int) -> None:
        """Wait until the old standby is the active controller and reports an empty task.

        The task alone is empty before the reboot too, so the host must also be the
        active controller. This makes sure a takeover really happened, so the
        sm-customer.log lines read afterwards belong to this swact.

        Args:
            standby_name (str): Host expected to take over as active controller.
            timeout (int): Maximum number of seconds to wait.
        """

        def get_task() -> str:
            try:
                ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
                if not SystemHostListKeywords(ssh_connection).is_active_controller(standby_name):
                    get_logger().log_info(f"{standby_name} is not the active controller yet")
                    return "not-active"
                host_show = SystemHostShowKeywords(ssh_connection).get_system_host_show_output(standby_name)
                return host_show.get_system_host_show_object().get_task() or ""
            except Exception as error:
                get_logger().log_info(f"Could not read task of {standby_name} yet: {error}")
                return "unknown"

        validate_equals_with_retry(get_task, "", f"{standby_name} is active and its task is cleared", timeout=timeout, polling_sleep_time=10)

    def wait_for_nodes_ready(self, hosts: List[str], timeout: int, polling_sleep_time: int = 5) -> None:
        """Wait for the Kubernetes nodes of the given hosts to be Ready.

        Args:
            hosts (List[str]): Host names whose nodes must be Ready.
            timeout (int): Maximum number of seconds to wait.
            polling_sleep_time (int): Number of seconds to sleep between polls.
        """

        def get_nodes_not_ready() -> List[str]:
            try:
                ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
                nodes = KubectlNodesKeywords(ssh_connection).get_kubectl_nodes().get_nodes()
            except Exception as error:
                get_logger().log_info(f"Could not read kubectl nodes yet: {error}")
                return ["unknown"]
            not_ready = sorted(node.get_name() for node in nodes if node.get_name() in hosts and node.get_status() != "Ready")
            if not_ready:
                get_logger().log_info(f"{not_ready} not ready yet")
            return not_ready

        validate_equals_with_retry(get_nodes_not_ready, [], f"Nodes {hosts} are Ready", timeout=timeout, polling_sleep_time=polling_sleep_time)

    def get_controller_time(self) -> datetime.datetime:
        """Get the current time of the active controller in the sm-customer.log timestamp format.

        Returns:
            datetime.datetime: Current controller time (naive, same clock as the log lines).
        """
        ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
        output = ssh_connection.send("date +%Y-%m-%dT%H:%M:%S.%3N")
        return datetime.datetime.strptime(output[0].strip(), "%Y-%m-%dT%H:%M:%S.%f")

    def validate_swact_log_is_fresh(self, start_pattern: str, not_before: datetime.datetime, log_file: Optional[str] = None) -> None:
        """Validate that the swact start line in an SM log was written after the given time.

        KpiExtractor reads the last matching line without a time filter, so a line
        left by an earlier swact would give a wrong KPI.

        Args:
            start_pattern (str): Regex of the swact start line, as used by KpiExtractor.
            not_before (datetime.datetime): Controller time taken before the swact or reboot started.
            log_file (Optional[str]): Log file that holds the start line. Defaults to sm-customer.log.

        Raises:
            ValueError: If the start line is missing or has no timestamp.
        """
        ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
        extractor = KpiExtractor(ssh_connection)
        log_file = log_file or extractor.sm_customer_log
        output = ssh_connection.send(f"grep -a -E '{start_pattern}' {log_file} | tail -1")
        if not output or not output[0].strip():
            raise ValueError(f"Pattern not found in {log_file}: {start_pattern}")
        match = re.search(extractor.timestamp_pattern, output[0])
        if not match:
            raise ValueError(f"Timestamp not found in log line: {output[0]}")
        start_timestamp = datetime.datetime.strptime(match.group(), extractor.timestamp_format)
        validate_greater_than_or_equal(start_timestamp, not_before - LOG_CLOCK_TOLERANCE, f"Swact start line ({start_timestamp}) was written after the test started ({not_before})")

    def record_time_kpi(self, kpi_name: str, kpi_value: float) -> None:
        """Record a swact time KPI measurement.

        Args:
            kpi_name (str): KPI name, e.g. swact or uncontrolled-swact.
            kpi_value (float): Measured time in seconds.
        """
        lab_name = ConfigurationManager.get_lab_config().get_lab_name()
        kpi = Kpi(
            product="WRCP",
            kpi_category="Sanity",
            kpi_name=kpi_name,
            kpi_node_role="controller",
            kpi_detail="duration",
            kpi_group="swact",
            kpi_unit="s",
            kpi_description=kpi_name,
        )
        kpi_measure = KpiMeasure(kpi=kpi, kpi_value=kpi_value, kpi_measure_details={"lab_name": lab_name}, notes=f"{kpi_name} time measured from {SM_CUSTOMER_LOG_PATH}")
        KpiRecorderKeywords().record_kpi_measures([kpi_measure])

    def check_controllers_health(self, ssh_connection: SSHConnection, recover_out_of_date_hosts: bool = True) -> None:
        """Make sure both controllers are healthy before the KPI is measured.

        When recover_out_of_date_hosts is True, locks/unlocks only the hosts that
        report the config out-of-date alarm, the standby controller first and the
        active controller (after a swact) last. When it is False, the alarm is
        treated as an unhealthy host and the check fails. Finally verifies that two
        controllers are enabled.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
            recover_out_of_date_hosts (bool): If True, lock/unlock hosts with the config out-of-date alarm to clear it. If False, fail when the alarm is present.
        """
        alarm_list_keywords = AlarmListKeywords(ssh_connection)
        out_of_date_hosts = sorted({alarm.get_entity_id().replace("host=", "") for alarm in alarm_list_keywords.alarm_list() if alarm.get_alarm_id() == CONFIG_OUT_OF_DATE_ALARM_ID})
        if out_of_date_hosts and recover_out_of_date_hosts:
            get_logger().log_info(f"Alarm {CONFIG_OUT_OF_DATE_ALARM_ID} present on {out_of_date_hosts}, lock/unlock them to clear it")
            host_list_keywords = SystemHostListKeywords(ssh_connection)
            out_of_date_hosts.sort(key=host_list_keywords.is_active_controller)
            for host in out_of_date_hosts:
                SystemHostSwactKeywords(ssh_connection).swact_if_active(host)
                # A swact moves the OAM floating IP, so the old connection is stale.
                ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
                lock_keywords = SystemHostLockKeywords(ssh_connection)
                lock_keywords.lock_host(host)
                lock_keywords.unlock_host(host, exclude_alarm_ids=[CONFIG_OUT_OF_DATE_ALARM_ID])
            # The connection may have been replaced after a swact, so use a fresh AlarmListKeywords.
            alarm_list_keywords = AlarmListKeywords(ssh_connection)
            validate_equals_with_retry(
                lambda: alarm_list_keywords.is_alarm_present(CONFIG_OUT_OF_DATE_ALARM_ID),
                False,
                "Config out-of-date alarm is cleared",
                timeout=ALARM_CLEAR_TIMEOUT,
                polling_sleep_time=5,
            )
        else:
            validate_equals(out_of_date_hosts, [], f"No host reports the config out-of-date alarm {CONFIG_OUT_OF_DATE_ALARM_ID}")

        ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
        controllers = SystemHostListKeywords(ssh_connection).get_controllers()
        enabled_controllers = [controller for controller in controllers if controller.get_operational() == "enabled"]
        validate_greater_than_or_equal(len(enabled_controllers), 2, "Two healthy controllers are present on the system")

    def wait_for_standby_ready(self, ssh_connection: SSHConnection) -> None:
        """Wait until the standby controller is able to take over.

        The standby must be unlocked/enabled/available, every service group must be
        settled, and no service group alarm may be raised (DRBD resync after an
        unlock or reboot raises one). A swact or reboot issued before that is
        rejected, or the old active controller comes back as active.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        swact_keywords = SystemHostSwactKeywords(ssh_connection)
        swact_keywords.wait_for_standby_available(timeout=STANDBY_READY_TIMEOUT)
        swact_keywords.wait_for_services_settled()
        alarm_list_keywords = AlarmListKeywords(ssh_connection)
        for alarm_id in (SERVICE_GROUP_STATE_ALARM_ID, SERVICE_GROUP_REDUNDANCY_ALARM_ID):
            validate_equals_with_retry(
                lambda alarm_id=alarm_id: alarm_list_keywords.is_alarm_present(alarm_id),
                False,
                f"Service group alarm {alarm_id} is cleared",
                timeout=STANDBY_READY_TIMEOUT,
                polling_sleep_time=30,
            )

    def register_swact_back(self, request: FixtureRequest, original_active_name: str) -> None:
        """Register a finalizer that swacts back to the original active controller.

        Args:
            request (FixtureRequest): Pytest request used to register the finalizer.
            original_active_name (str): Controller that was active before the test.
        """

        def teardown() -> None:
            get_logger().log_teardown_step("Swact back to the original active controller")
            ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
            if SystemHostListKeywords(ssh_connection).is_active_controller(original_active_name):
                get_logger().log_info(f"{original_active_name} is already the active controller, no swact needed")
                return
            self.wait_for_standby_ready(ssh_connection)
            SystemHostSwactKeywords(ssh_connection).ensure_controller_is_active(original_active_name)

        request.addfinalizer(teardown)
