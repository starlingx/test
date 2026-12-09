"""Verify a swact moves between controller-0 and controller-1 and leaves controller-2 alone."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than_or_equal, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.linux.systemctl.systemctl_show_keywords import SystemCTLShowKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_swact_between_service_manager_pair(request: FixtureRequest) -> None:
    """Verify a swact moves between controller-0 and controller-1 and leaves controller-2 alone.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Swact to the other Service Manager controller
        2. Check controller-2 is healthy, did not reboot and has no active Service Manager
        3. Check a swact of controller-2 is rejected
        4. Swact back to the original active controller

    Teardown:
        - Restore the original active controller

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    system_host_swact_keywords = SystemHostSwactKeywords(ssh_connection)
    original_active = system_host_list_keywords.get_active_controller().get_host_name()
    mate = "controller-1" if original_active == "controller-0" else "controller-0"
    uptime_before = system_host_list_keywords.get_uptime("controller-2")

    def restore_active_controller() -> None:
        get_logger().log_teardown_step("Restore the original active controller")
        system_host_swact_keywords.wait_for_services_settled()
        system_host_swact_keywords.ensure_controller_is_active(original_active)

    request.addfinalizer(restore_active_controller)

    get_logger().log_test_case_step("Swact to the other Service Manager controller")
    system_host_swact_keywords.host_swact()
    system_host_swact_keywords.wait_for_services_settled()
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), mate, f"{mate} is active")

    get_logger().log_test_case_step("Check controller-2 is healthy, did not reboot and has no active Service Manager")
    controller_2 = system_host_list_keywords.get_system_host_list().get_host("controller-2")
    validate_equals(controller_2.is_host_healthy(), True, "controller-2 is healthy")
    validate_greater_than_or_equal(system_host_list_keywords.get_uptime("controller-2"), uptime_before, "controller-2 did not reboot")
    sm_state = SystemCTLShowKeywords(lab_connection_keywords.get_ssh_pass("controller-2")).get_property("sm.service", "ActiveState")
    validate_equals(sm_state in ["inactive", "failed"], True, f"The Service Manager is not active on controller-2, state is {sm_state}")

    get_logger().log_test_case_step("Check a swact of controller-2 is rejected")
    error = system_host_swact_keywords.host_swact_with_error("controller-2")
    validate_str_contains(
        error,
        "Swact action not allowed for controller-2. Only the Service Manager managed controllers (controller-0, controller-1) host swactable services.",
        "Swact of controller-2 is rejected",
    )

    get_logger().log_test_case_step("Swact back to the original active controller")
    system_host_swact_keywords.host_swact()
    system_host_swact_keywords.wait_for_services_settled()
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), original_active, f"{original_active} is active again")
