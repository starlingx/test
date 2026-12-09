"""Verify the OAM network can not be assigned to controller-2."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_not_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.interface.system_interface_network_keywords import SystemInterfaceNetworkKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_oam_network_rejected_on_controller_2(request: FixtureRequest) -> None:
    """Verify the OAM network can not be assigned to controller-2.

    Preconditions:
        - All three controllers are unlocked, enabled and available
        - controller-2 has a platform interface that does not carry the pxeboot network

    Setup:
        - None

    Test Steps:
        1. Check the assignment of the OAM network to controller-2 is rejected
        2. Check controller-2 has no OAM network assigned

    Teardown:
        - Remove the OAM network from controller-2 if it was assigned

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    interface_network_keywords = SystemInterfaceNetworkKeywords(ssh_connection)
    interface_names = interface_network_keywords.get_interface_network_list("controller-2").get_interface_names_without_network("pxeboot")
    validate_not_equals(interface_names, [], "controller-2 has a platform interface without the pxeboot network")

    def remove_oam_network() -> None:
        get_logger().log_teardown_step("Remove the OAM network from controller-2 if it was assigned")
        assignments = interface_network_keywords.get_interface_network_list("controller-2")
        if assignments.has_network("oam"):
            interface_network_keywords.interface_network_remove(assignments.get_interface_network("oam").get_uuid())

    request.addfinalizer(remove_oam_network)

    get_logger().log_test_case_step("Check the assignment of the OAM network to controller-2 is rejected")
    error = interface_network_keywords.interface_network_assign_with_error("controller-2", interface_names[0], "oam")
    validate_str_contains(error, "The 'oam' network type is only supported on controller-0 and controller-1 of a multiplex system.", "The OAM assignment is rejected")

    get_logger().log_test_case_step("Check controller-2 has no OAM network assigned")
    validate_equals(interface_network_keywords.get_interface_network_list("controller-2").has_network("oam"), False, "controller-2 has no OAM network")
