"""Verify the Service Manager services run only on controller-0 and controller-1."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.linux.systemctl.systemctl_show_keywords import SystemCTLShowKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_service_manager_pair_only() -> None:
    """Verify the Service Manager services run only on controller-0 and controller-1.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check the service unit names are known on the active controller
        2. Check the Service Manager is active on controller-0 and controller-1
        3. Check the Service Manager services are not active on controller-2
        4. Check a swact of controller-2 is rejected

    Teardown:
        - None
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    service_units = ["sm.service", "sm-api.service", "hbsAgent.service"]

    get_logger().log_test_case_step("Check the service unit names are known on the active controller")
    for unit_name in service_units:
        load_state = SystemCTLShowKeywords(ssh_connection).get_property(unit_name, "LoadState")
        validate_equals(load_state, "loaded", f"{unit_name} is loaded on the active controller")

    get_logger().log_test_case_step("Check the Service Manager is active on controller-0 and controller-1")
    for host_name in ["controller-0", "controller-1"]:
        host_connection = lab_connection_keywords.get_ssh_for_hostname(host_name)
        active_state = SystemCTLShowKeywords(host_connection).get_property("sm.service", "ActiveState")
        validate_equals(active_state, "active", f"The Service Manager is active on {host_name}")

    get_logger().log_test_case_step("Check the Service Manager services are not active on controller-2")
    controller_2_keywords = SystemCTLShowKeywords(lab_connection_keywords.get_ssh_pass("controller-2"))
    for unit_name in service_units:
        active_state = controller_2_keywords.get_property(unit_name, "ActiveState")
        validate_equals(active_state in ["inactive", "failed"], True, f"{unit_name} is not active on controller-2, state is {active_state}")

    get_logger().log_test_case_step("Check a swact of controller-2 is rejected")
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_before = system_host_list_keywords.get_active_controller().get_host_name()
    error = SystemHostSwactKeywords(ssh_connection).host_swact_with_error("controller-2")
    validate_str_contains(
        error,
        "Swact action not allowed for controller-2. Only the Service Manager managed controllers (controller-0, controller-1) host swactable services.",
        "Swact of controller-2 is rejected",
    )
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), active_before, "The active controller is unchanged")
