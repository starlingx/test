"""Verify controller-2 recovers from a reboot while unlocked without a swact."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_controller_2_unlocked_reboot() -> None:
    """Verify controller-2 recovers from a reboot while unlocked without a swact.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Reboot controller-2 while it is unlocked
        2. Check the controller-2 uptime restarts
        3. Check controller-2 becomes healthy
        4. Check the active controller is unchanged and the Kubernetes API is available

    Teardown:
        - None
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_before = system_host_list_keywords.get_active_controller().get_host_name()
    uptime_before = system_host_list_keywords.get_uptime("controller-2")

    def is_uptime_restarted() -> bool:
        return system_host_list_keywords.get_uptime("controller-2") < uptime_before

    def is_controller_2_healthy() -> bool:
        return system_host_list_keywords.get_system_host_list().get_host("controller-2").is_host_healthy()

    get_logger().log_test_case_step("Reboot controller-2 while it is unlocked")
    SystemHostRebootKeywords(lab_connection_keywords.get_ssh_pass("controller-2")).host_graceful_reboot()

    get_logger().log_test_case_step("Check the controller-2 uptime restarts")
    validate_equals_with_retry(is_uptime_restarted, True, "controller-2 rebooted", timeout=900, polling_sleep_time=10)

    get_logger().log_test_case_step("Check controller-2 becomes healthy")
    validate_equals_with_retry(is_controller_2_healthy, True, "controller-2 is unlocked, enabled and available", timeout=1800, polling_sleep_time=15)

    get_logger().log_test_case_step("Check the active controller is unchanged and the Kubernetes API is available")
    validate_equals(system_host_list_keywords.get_active_controller().get_host_name(), active_before, "No swact happened")
    KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available()
