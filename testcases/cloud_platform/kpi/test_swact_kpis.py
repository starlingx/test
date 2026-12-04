"""KPI tests measuring controlled and uncontrolled controller swact time."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.kpi.swact_kpi_keywords import SwactKpiKeywords
from keywords.system_test.kpi_extractor import KpiExtractor

SWACT_TIMEOUT = 600  # Standby controller active with task cleared after the reboot
REBOOT_TIMEOUT = 2400  # Rebooted host available and node Ready again 
NODES_READY_TIMEOUT = 60  # Nodes Ready after a controlled swact (raised to 60 s for 26.10)


@mark.p1
@mark.lab_has_standby_controller
def test_swact_controller_platform(request: FixtureRequest) -> None:
    """KPI-SWACT-001: Measure the controlled controller swact KPI.

    Swacts the active controller and measures the swact time from sm-customer.log.

    Preconditions:
        - System has two healthy controllers (not simplex)

    Setup:
        - Establish SSH connection to active controller
        - Check that both controllers are healthy
        - Register swact back to the original active controller

    Test Steps:
        1. Unlock standby controller
        2. Swact controller
        3. Get swact controller time in seconds from logs

    Teardown:
        - Swact back to the original active controller
    """
    get_logger().log_setup_step("Establish SSH connection to active controller")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Check that both controllers are healthy")
    SwactKpiKeywords().check_controllers_health(ssh_connection)

    host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_controller = host_list_keywords.get_active_controller().get_host_name()
    standby_controller = host_list_keywords.get_standby_controller().get_host_name()
    SwactKpiKeywords().register_swact_back(request, active_controller)

    get_logger().log_test_case_step("Unlock standby controller")
    SwactKpiKeywords().wait_for_standby_ready(ssh_connection)

    get_logger().log_test_case_step("Swact controller")
    swact_start_time = SwactKpiKeywords().get_controller_time()
    SystemHostSwactKeywords(ssh_connection).host_swact()

    get_logger().log_info("Check hosts are Ready in kubectl get nodes after swact")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    swact_kpi_keywords = SwactKpiKeywords()
    swact_kpi_keywords.wait_for_nodes_ready([active_controller, standby_controller], NODES_READY_TIMEOUT)

    get_logger().log_test_case_step("Get swact controller time in seconds from logs")
    final_time = KpiExtractor(ssh_connection).extract_swact_timing(standby_controller)
    get_logger().log_info(f"Swact time: {final_time} seconds")
    validate_greater_than(final_time, 0, "Swact time is measured from the logs")
    swact_kpi_keywords.validate_swact_log_is_fresh(f"node-scn\\s+\\|\\s+{standby_controller}\\s+\\|\\s+\\|\\s+swact", swact_start_time)
    swact_kpi_keywords.record_time_kpi("swact", final_time)


@mark.p1
@mark.lab_has_standby_controller
def test_swact_uncontrolled_platform(request: FixtureRequest) -> None:
    """KPI-SWACT-002: Measure the uncontrolled controller swact KPI.

    Reboots the active controller and measures the uncontrolled swact time from
    sm-customer.log.

    Preconditions:
        - System has two healthy controllers (not simplex)

    Setup:
        - Establish SSH connection to active controller
        - Check that both controllers are healthy
        - Register swact back to the original active controller

    Test Steps:
        1. Unlock standby controller
        2. Reboot active controller
        3. Check active controller is ready
        4. Get uncontrolled swact time in seconds from logs

    Teardown:
        - Swact back to the original active controller
    """
    get_logger().log_setup_step("Establish SSH connection to active controller")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Check that both controllers are healthy")
    SwactKpiKeywords().check_controllers_health(ssh_connection)

    host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_controller = host_list_keywords.get_active_controller().get_host_name()
    standby_controller = host_list_keywords.get_standby_controller().get_host_name()
    SwactKpiKeywords().register_swact_back(request, active_controller)

    get_logger().log_test_case_step("Unlock standby controller")
    SwactKpiKeywords().wait_for_standby_ready(ssh_connection)

    get_logger().log_test_case_step("Reboot active controller")
    reboot_start_time = SwactKpiKeywords().get_controller_time()
    SystemHostRebootKeywords(ssh_connection).host_force_reboot_no_wait_non_interactive()
    # The host is rebooting; closing the connection unblocks the SSH thread stuck on it
    # so the process can exit on its own after the run.
    ssh_connection.close()
    SwactKpiKeywords().wait_for_standby_task_clear(standby_controller, SWACT_TIMEOUT)

    get_logger().log_test_case_step("Check active controller is ready")
    # The rebooted controller needs minutes (not the 30s default) to rejoin
    # kubernetes after an uncontrolled swact, so allow the full reboot window.
    hosts = [active_controller, standby_controller]
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    validate_equals(SystemHostListKeywords(ssh_connection).is_active_controller(standby_controller), True, f"{standby_controller} took over as the active controller")
    for host in hosts:
        SystemHostListKeywords(ssh_connection).wait_for_host_availability(host, ["available"], timeout=REBOOT_TIMEOUT)
    swact_kpi_keywords = SwactKpiKeywords()
    swact_kpi_keywords.wait_for_nodes_ready(hosts, REBOOT_TIMEOUT)

    get_logger().log_test_case_step("Get uncontrolled swact time in seconds from logs")
    final_time = KpiExtractor(ssh_connection).extract_uncontrolled_swact_timing()
    get_logger().log_info(f"Uncontrolled swact time: {final_time} seconds")
    validate_greater_than(final_time, 0, "Uncontrolled swact time is measured from the logs")
    extractor = KpiExtractor(ssh_connection)
    swact_kpi_keywords.validate_swact_log_is_fresh(extractor.uncontrolled_swact_start_pattern, reboot_start_time, log_file=extractor.sm_log)
    swact_kpi_keywords.record_time_kpi("uncontrolled-swact", final_time)
