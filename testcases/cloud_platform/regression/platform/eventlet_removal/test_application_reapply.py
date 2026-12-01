"""Eventlet removal: application apply/reapply tests (conductor cast path)."""

from pytest import mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals_with_retry
from keywords.ceph.ceph_status_keywords import CephStatusKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords

APPLY_TIMEOUT_SECONDS = 1800
CEPH_HEALTH_TIMEOUT_SECONDS = 600
ALARM_DWELL_SECONDS = 60


@mark.p1
@mark.lab_has_rook_ceph
def test_rook_ceph_reapply_completes_and_ceph_healthy():
    """Reapplying rook-ceph completes, its pods are ready and ceph stays healthy.

    The large-application reapply test. rook-ceph runs many helm releases and pods for
    minutes, which exercises the conductor apply path hard. The apply request
    is a cast that returns early, so the outcome is checked through the application status, the pod
    state and ceph health. Runs only on labs that use rook-ceph.

    Preconditions:
        - rook-ceph is applied and ceph is HEALTH_OK
        - System is healthy and no alarms are raised

    Setup:
        None

    Test Steps:
        1. Verify rook-ceph is applied and ceph is healthy before the reapply
        2. Reapply rook-ceph and wait for it to be applied again
        3. Verify every pod in the rook-ceph namespace is ready
        4. Verify ceph is healthy again and no alarms remain

    Teardown:
        None
    """
    application_name = ConfigurationManager.get_app_config().get_rook_ceph_app_name()
    namespace = "rook-ceph"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    ceph_keywords = CephStatusKeywords(ssh_connection)
    application_list_keywords = SystemApplicationListKeywords(ssh_connection)
    pods_keywords = KubectlGetPodsKeywords(ssh_connection)

    def count_unready_pods() -> int:
        """Count the pods of the namespace that are not ready, ignoring finished job pods."""
        return len(pods_keywords.get_pods(namespace=namespace).get_not_ready_pods())

    get_logger().log_test_case_step(f"Verifying {application_name} is applied and ceph is healthy before the reapply")
    application_list_keywords.validate_app_status(application_name, "applied")
    ceph_keywords.wait_for_ceph_health_status(expect_health_status=True, timeout=CEPH_HEALTH_TIMEOUT_SECONDS)

    get_logger().log_test_case_step(f"Reapplying {application_name}")
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(application_name, timeout=APPLY_TIMEOUT_SECONDS, polling_sleep_time=15)

    get_logger().log_test_case_step(f"Verifying every pod in namespace {namespace} is ready")
    validate_equals_with_retry(count_unready_pods, 0, f"Number of pods that are not ready in namespace {namespace}", timeout=CEPH_HEALTH_TIMEOUT_SECONDS, polling_sleep_time=15)

    get_logger().log_test_case_step("Verifying ceph is healthy again and no alarms remain")
    ceph_keywords.wait_for_ceph_health_status(expect_health_status=True, timeout=CEPH_HEALTH_TIMEOUT_SECONDS)
    AlarmListKeywords(ssh_connection).wait_for_all_alarms_cleared_excluding(tolerate_query_failure=True, dwell_seconds=ALARM_DWELL_SECONDS)
