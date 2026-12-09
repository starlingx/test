"""Verify controller-2 recovers from a lock, reboot and unlock without a swact."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_controller_2_locked_reboot(request: FixtureRequest) -> None:
    """Verify controller-2 recovers from a lock, reboot and unlock without a swact.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Lock controller-2
        2. Reboot controller-2
        3. Unlock controller-2
        4. Check the active controller is unchanged and the Kubernetes API is available

    Teardown:
        - Unlock controller-2 if it is locked

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)
    active_before = system_host_list_keywords.get_active_controller().get_host_name()

    def unlock_controller_2() -> None:
        get_logger().log_teardown_step("Unlock controller-2 if it is locked")
        system_host_lock_keywords.ensure_host_unlocked("controller-2")

    request.addfinalizer(unlock_controller_2)

    get_logger().log_test_case_step("Lock controller-2")
    system_host_lock_keywords.lock_host("controller-2")

    get_logger().log_test_case_step("Reboot controller-2")
    SystemHostRebootKeywords(ssh_connection).host_reboot("controller-2")

    get_logger().log_test_case_step("Unlock controller-2")
    system_host_lock_keywords.unlock_host("controller-2")

    get_logger().log_test_case_step("Check the active controller is unchanged and the Kubernetes API is available")
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), active_before, "No swact happened")
    KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available()
