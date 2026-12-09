"""Verify a controller can not be deleted when only three controllers remain."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_delete_keywords import SystemHostDeleteKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_delete_below_three_controllers_rejected(request: FixtureRequest) -> None:
    """Verify a controller can not be deleted when only three controllers remain.

    Preconditions:
        - The system has exactly three controllers, all unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Lock controller-2
        2. Check the delete of controller-2 is rejected
        3. Check the system still has three controllers

    Teardown:
        - Unlock controller-2

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)
    # With more than three controllers the delete would be accepted.
    validate_equals(len(system_host_list_keywords.get_controllers()), 3, "The system has exactly three controllers")

    def unlock_controller_2() -> None:
        get_logger().log_teardown_step("Unlock controller-2")
        system_host_lock_keywords.ensure_host_unlocked("controller-2")

    request.addfinalizer(unlock_controller_2)

    get_logger().log_test_case_step("Lock controller-2")
    system_host_lock_keywords.lock_host("controller-2")

    get_logger().log_test_case_step("Check the delete of controller-2 is rejected")
    error = SystemHostDeleteKeywords(ssh_connection).host_delete_with_error("controller-2")
    validate_str_contains(error, "host-delete rejected: a multiplex system needs at least 3 controllers.", "The delete is rejected")

    get_logger().log_test_case_step("Check the system still has three controllers")
    validate_equals(len(system_host_list_keywords.get_controllers()), 3, "No controller was deleted")
