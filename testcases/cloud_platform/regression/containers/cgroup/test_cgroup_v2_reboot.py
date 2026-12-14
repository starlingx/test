"""Test that cgroup v2 persists across a host reboot.

Verifies that after a host is rebooted with 'sudo reboot' and returns to service on its own, it is
still running cgroup v2 and the cgroup service parameters are unchanged.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.cgroup.cgroup_keywords import CgroupKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords

REBOOT_TIMEOUT_SECONDS = 1800


@mark.p3
def test_cgroup_v2_persists_after_host_reboot(request: FixtureRequest) -> None:
    """Verify cgroup v2 and the cgroup service parameters survive a host reboot.

    The standby controller is rebooted when the lab has one, so the platform stays up. On a lab with a
    single controller, that controller is rebooted and the platform is unavailable until it returns.
    The test never unlocks the host: it must return to service on its own.

    Preconditions:
        - The system is running cgroup v2

    Test Steps:
        1. Select the host to reboot
        2. Confirm the host is running cgroup v2
        3. Record the cgroup service parameters
        4. Reboot the host with sudo reboot and wait for it to be unlocked, enabled and available again
        5. Confirm the host is still running cgroup v2
        6. Verify the cgroup service parameters are unchanged

    Teardown:
        - Wait for the rebooted host to be available. It returns at once when this test fails before the reboot or
          after the host is back, and it waits while the host is down for less than the SSH reconnect window (about
          10 minutes). A longer outage ends the wait with an error instead of waiting further.

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    host_list_keywords = SystemHostListKeywords(ssh)

    get_logger().log_test_case_step("Select the host to reboot")
    if len(host_list_keywords.get_system_host_list().get_controllers()) > 1:
        host_name = host_list_keywords.get_standby_controller().get_host_name()
    else:
        host_name = host_list_keywords.get_active_controller().get_host_name()
    get_logger().log_info(f"Host to reboot: {host_name}")

    def wait_for_host_available() -> None:
        """Wait for the rebooted host to be available again."""
        get_logger().log_teardown_step(f"Wait for {host_name} to be available")
        # The connection opened at the start of the test keeps retrying for about 10 minutes (the SSH reconnect window).
        # After that it returns nothing and this wait raises, because the retry below does not catch errors.
        host_list_keywords.wait_for_host_availability(host_name, ["available"], timeout=REBOOT_TIMEOUT_SECONDS)

    # Registered before the reboot, so a failure after the reboot is sent still waits for the host while it is down for
    # less than the SSH reconnect window. If the host never rebooted, it is already available and this returns at once.
    request.addfinalizer(wait_for_host_available)

    get_logger().log_test_case_step(f"Confirm {host_name} is running cgroup v2")
    CgroupKeywords(LabConnectionKeywords().get_ssh_for_hostname(host_name)).validate_cgroup_v2()

    get_logger().log_test_case_step("Record the cgroup service parameters")
    parameters_before = CgroupKeywords(ssh).get_cgroup_service_parameters()
    validate_equals(parameters_before.has_parameters(), True, "at least one cgroup service parameter exists before the reboot")
    summaries_before = parameters_before.get_parameter_summaries()
    get_logger().log_info(f"Cgroup service parameters before the reboot: {summaries_before}")

    get_logger().log_test_case_step(f"Reboot {host_name} with sudo reboot and wait for it to be unlocked, enabled and available again")
    uptime_before_reboot = host_list_keywords.get_uptime(host_name)
    SystemHostRebootKeywords(LabConnectionKeywords().get_ssh_for_hostname(host_name)).host_graceful_reboot_no_wait()
    is_rebooted = SystemHostRebootKeywords(LabConnectionKeywords().get_active_controller_ssh()).wait_for_force_reboot(host_name, uptime_before_reboot, REBOOT_TIMEOUT_SECONDS)
    validate_equals(is_rebooted, True, f"{host_name} rebooted and returned to service on its own within {REBOOT_TIMEOUT_SECONDS} seconds")

    get_logger().log_test_case_step(f"Confirm {host_name} is still running cgroup v2")
    CgroupKeywords(LabConnectionKeywords().get_ssh_for_hostname(host_name)).validate_cgroup_v2()

    get_logger().log_test_case_step("Verify the cgroup service parameters are unchanged")
    summaries_after = CgroupKeywords(LabConnectionKeywords().get_active_controller_ssh()).get_cgroup_service_parameters().get_parameter_summaries()
    get_logger().log_info(f"Cgroup service parameters after the reboot: {summaries_after}")
    validate_equals(summaries_after, summaries_before, "the cgroup service parameters are the same after the reboot")
