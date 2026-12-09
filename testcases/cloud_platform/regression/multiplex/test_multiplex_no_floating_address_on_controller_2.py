"""Verify controller-2 never holds a floating address, also across swacts."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.addrpool.system_addrpool_list_keywords import SystemAddrpoolListKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.linux.ip.ip_keywords import IPKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_no_floating_address_on_controller_2(request: FixtureRequest) -> None:
    """Verify controller-2 never holds a floating address, also across swacts.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check the active controller holds the management floating address
        2. Swact to the other Service Manager controller
        3. Swact back to the original active controller
        4. Check controller-2 holds no floating address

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
    address_pools = SystemAddrpoolListKeywords(ssh_connection).get_system_addrpool_list()
    floating_addresses = [pool.get_floating_address() for pool in address_pools.get_addrpool() if any(name in pool.get_name() for name in ["management", "cluster-host", "oam", "pxeboot"]) and pool.get_floating_address() != "None"]

    def restore_active_controller() -> None:
        get_logger().log_teardown_step("Restore the original active controller")
        system_host_swact_keywords.wait_for_services_settled()
        system_host_swact_keywords.ensure_controller_is_active(original_active)

    request.addfinalizer(restore_active_controller)

    get_logger().log_test_case_step("Check the active controller holds the management floating address")
    management_floating_address = address_pools.get_floating_address_by_name("management")
    validate_equals(IPKeywords(ssh_connection).is_address_configured(management_floating_address), True, "The active controller holds the management floating address")

    get_logger().log_test_case_step("Swact to the other Service Manager controller")
    system_host_swact_keywords.host_swact()
    system_host_swact_keywords.wait_for_services_settled()

    get_logger().log_test_case_step("Swact back to the original active controller")
    system_host_swact_keywords.host_swact()
    system_host_swact_keywords.wait_for_services_settled()
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), original_active, f"{original_active} is active again")

    get_logger().log_test_case_step("Check controller-2 holds no floating address")
    controller_2_ip_keywords = IPKeywords(lab_connection_keywords.get_ssh_pass("controller-2"))
    for address in floating_addresses:
        validate_equals(controller_2_ip_keywords.is_address_configured(address), False, f"controller-2 does not hold {address}")
