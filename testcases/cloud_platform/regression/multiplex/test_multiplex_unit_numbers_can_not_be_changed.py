"""Verify every controller has a unit number that can not be changed."""

from typing import List

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.host.system_host_update_keywords import SystemHostUpdateKeywords


def get_unit_numbers(ssh_connection: SSHConnection) -> List[int]:
    """Get the unit number of each of the three controllers.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.

    Returns:
        List[int]: Unit numbers of controller-0, controller-1 and controller-2.
    """
    system_host_show_keywords = SystemHostShowKeywords(ssh_connection)
    return [system_host_show_keywords.get_system_host_show_output(f"controller-{index}").get_system_host_show_object().get_unit_number() for index in range(3)]


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_unit_numbers_can_not_be_changed() -> None:
    """Verify every controller has a unit number that can not be changed.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check the unit numbers are 0, 1 and 2
        2. Check a manual unit number change is rejected

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Check the unit numbers are 0, 1 and 2")
    validate_equals(get_unit_numbers(ssh_connection), [0, 1, 2], "Each controller has its unit number")

    get_logger().log_test_case_step("Check a manual unit number change is rejected")
    error = SystemHostUpdateKeywords(ssh_connection).system_host_update_with_error("controller-2", {"unit_number": "5"})
    validate_str_contains(error, "The unit_number field can not be modified; it is assigned by the system when a controller is configured.", "The unit number change is rejected")
    validate_equals(get_unit_numbers(ssh_connection), [0, 1, 2], "The unit numbers are unchanged")
