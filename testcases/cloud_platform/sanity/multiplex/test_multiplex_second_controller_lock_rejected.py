"""Verify only one controller of a multiplex system can be locked at a time."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_second_controller_lock_rejected(request: FixtureRequest) -> None:
    """Verify only one controller of a multiplex system can be locked at a time.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Lock controller-2
        2. Check a lock of the standby Service Manager controller is rejected

    Teardown:
        - Unlock the standby Service Manager controller if its lock was accepted
        - Unlock controller-2

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)
    active = system_host_list_keywords.get_active_controller().get_host_name()
    standby = "controller-1" if active == "controller-0" else "controller-0"
    expected_error = "Only one controller can be locked at a time on a multiplex system."
    # Set by the lock step below and read by the unlock_standby finalizer
    standby_lock_output = ""

    def unlock_controller_2() -> None:
        get_logger().log_teardown_step("Unlock controller-2")
        system_host_lock_keywords.ensure_host_unlocked("controller-2")

    request.addfinalizer(unlock_controller_2)

    def unlock_standby() -> None:
        get_logger().log_teardown_step(f"Unlock {standby} if its lock was accepted")
        if standby_lock_output and expected_error not in standby_lock_output:
            # ensure_host_unlocked() skips a host that is still locking, so wait for the accepted lock to finish first
            system_host_lock_keywords.wait_for_host_locked(standby)
        system_host_lock_keywords.ensure_host_unlocked(standby)

    request.addfinalizer(unlock_standby)

    get_logger().log_test_case_step("Lock controller-2")
    system_host_lock_keywords.lock_host("controller-2")

    get_logger().log_test_case_step("Check a lock of the standby Service Manager controller is rejected")
    standby_lock_output = system_host_lock_keywords.lock_host_with_error(standby)
    validate_str_contains(standby_lock_output, expected_error, "Lock of a second controller is rejected")
    validate_equals(system_host_list_keywords.get_system_host_list().get_host(standby).is_host_healthy(), True, f"{standby} is still healthy")
