"""Verify a killed monitored process is restarted on controller-2 without a swact."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_not_none
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.linux.pkill.pkill_keywords import PkillKeywords
from keywords.linux.process_status.process_status_psr_keywords import ProcessStatusPsrKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_controller_2_process_recovery() -> None:
    """Verify a killed monitored process is restarted on controller-2 without a swact.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Kill the fsmond process on controller-2
        2. Check the process is restarted
        3. Check controller-2 is healthy and the process failure alarm is cleared
        4. Check the active controller is unchanged

    Teardown:
        - None
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    controller_2_connection = lab_connection_keywords.get_ssh_pass("controller-2")
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    process_status_keywords = ProcessStatusPsrKeywords(controller_2_connection)
    active_before = system_host_list_keywords.get_active_controller().get_host_name()
    old_pid = process_status_keywords.get_pid_by_process_name("fsmond")
    validate_not_none(old_pid, "fsmond is running on controller-2")

    def is_process_restarted() -> bool:
        new_pid = process_status_keywords.get_pid_by_process_name("fsmond")
        return new_pid is not None and new_pid != old_pid

    def is_controller_2_recovered() -> bool:
        is_healthy = system_host_list_keywords.get_system_host_list().get_host("controller-2").is_host_healthy()
        return is_healthy and not AlarmListKeywords(ssh_connection).is_alarm_present("200.006")

    get_logger().log_test_case_step("Kill the fsmond process on controller-2")
    PkillKeywords(controller_2_connection).pkill_signal("KILL", "fsmond")

    get_logger().log_test_case_step("Check the process is restarted")
    validate_equals_with_retry(is_process_restarted, True, "fsmond runs with a new process ID", timeout=300)

    get_logger().log_test_case_step("Check controller-2 is healthy and the process failure alarm is cleared")
    validate_equals_with_retry(is_controller_2_recovered, True, "controller-2 is healthy without a process failure alarm", timeout=600, polling_sleep_time=15)

    get_logger().log_test_case_step("Check the active controller is unchanged")
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), active_before, "No swact happened")
