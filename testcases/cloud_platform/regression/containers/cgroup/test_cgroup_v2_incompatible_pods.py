"""Tests for pods that use cgroup v1 paths on a cgroup v2 system.

Verifies that a pod that reads or writes the cgroup v1 cpu.shares path through a hostPath mount of
/sys/fs/cgroup fails cleanly, and that the node, the other pods and the alarms are not affected.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.validation.validation import validate_equals, validate_str_contains_with_retry
from keywords.cloud_platform.cgroup.cgroup_keywords import CgroupKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.fault_management.alarms.objects.alarm_list_output import AlarmListOutput
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.k8s.pods.kubectl_apply_pods_keywords import KubectlApplyPodsKeywords
from keywords.k8s.pods.kubectl_delete_pods_keywords import KubectlDeletePodsKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_logs_keywords import KubectlLogsKeywords

V1_CPU_SHARES_PATH = "/sys/fs/cgroup/cpu/cpu.shares"
POD_NAMESPACE = "default"
POD_RUNNING_TIMEOUT_SECONDS = 180
POD_LOG_TIMEOUT_SECONDS = 60
POD_LOG_POLL_INTERVAL_SECONDS = 5

READ_POD_NAME = "cgroup-v1-test"
READ_POD_YAML_RESOURCE = "resources/cloud_platform/containers/cgroup/cgroup_v1_read_test_pod.yaml"
READ_POD_REMOTE_YAML = "/home/sysadmin/cgroup_v1_read_test_pod.yaml"
# busybox cat prints this when the file does not exist, and the pod command prints the marker after it.
READ_POD_ERROR_LOG = "cat: can't open '/host-cgroup/cpu/cpu.shares': No such file or directory"
READ_POD_NOT_FOUND_MARKER = "V1_PATH_NOT_FOUND"

WRITE_POD_NAME = "cgroup-v1-write"
WRITE_POD_YAML_RESOURCE = "resources/cloud_platform/containers/cgroup/cgroup_v1_write_test_pod.yaml"
WRITE_POD_REMOTE_YAML = "/home/sysadmin/cgroup_v1_write_test_pod.yaml"
WRITE_POD_FAILED_MARKER = "WRITE_FAILED"


@mark.p2
def test_pod_reading_v1_cgroup_path_fails_gracefully(request: FixtureRequest) -> None:
    """Verify a pod that reads a cgroup v1 path fails to find it and leaves the system healthy.

    The pod mounts /sys/fs/cgroup read-only and reads cpu/cpu.shares, which exists only on cgroup v1.
    Does not test writing to the v1 path.

    Preconditions:
        - The system is running cgroup v2

    Test Steps:
        1. Confirm the system is running cgroup v2
        2. Verify the cgroup v1 cpu.shares path does not exist on the host
        3. Deploy the pod that reads the v1 path and wait for it to be Running
        4. Verify the pod log reports that the v1 path was not found
        5. Verify every node is Ready
        6. Verify all pods are healthy

    Teardown:
        - Delete the test pod
        - Delete the uploaded pod YAML file

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    CgroupKeywords(ssh).validate_cgroup_v2()

    get_logger().log_test_case_step(f"Verify the cgroup v1 path {V1_CPU_SHARES_PATH} does not exist on the host")
    validate_equals(FileKeywords(ssh).file_exists(V1_CPU_SHARES_PATH), False, f"{V1_CPU_SHARES_PATH} does not exist")

    def delete_pod_yaml() -> None:
        """Delete the uploaded pod YAML file."""
        get_logger().log_teardown_step("Delete uploaded pod YAML file")
        FileKeywords(ssh).delete_file(READ_POD_REMOTE_YAML)

    def delete_pod() -> None:
        """Delete the test pod."""
        get_logger().log_teardown_step(f"Delete pod '{READ_POD_NAME}'")
        KubectlDeletePodsKeywords(ssh).cleanup_pod(READ_POD_NAME, POD_NAMESPACE)

    # One resource per finalizer, registered before it is created. LIFO: the pod is deleted first, then the YAML file.
    request.addfinalizer(delete_pod_yaml)
    request.addfinalizer(delete_pod)

    get_logger().log_test_case_step("Deploy the pod that reads the cgroup v1 path and wait for it to be Running")
    FileKeywords(ssh).upload_file(get_stx_resource_path(READ_POD_YAML_RESOURCE), READ_POD_REMOTE_YAML)
    KubectlApplyPodsKeywords(ssh).apply_from_yaml(READ_POD_REMOTE_YAML, namespace=POD_NAMESPACE)
    KubectlGetPodsKeywords(ssh).wait_for_pod_status(READ_POD_NAME, "Running", POD_NAMESPACE, timeout=POD_RUNNING_TIMEOUT_SECONDS)

    get_logger().log_test_case_step("Verify the pod log reports that the cgroup v1 path was not found")
    logs_keywords = KubectlLogsKeywords(ssh)
    for expected_text in (READ_POD_ERROR_LOG, READ_POD_NOT_FOUND_MARKER):
        validate_str_contains_with_retry(
            lambda: logs_keywords.get_logs(READ_POD_NAME, POD_NAMESPACE),
            expected_text,
            f"log of pod '{READ_POD_NAME}' contains '{expected_text}'",
            timeout=POD_LOG_TIMEOUT_SECONDS,
            polling_sleep_time=POD_LOG_POLL_INTERVAL_SECONDS,
        )

    get_logger().log_test_case_step("Verify every node is Ready")
    KubectlNodesKeywords(ssh).validate_nodes_ready()

    get_logger().log_test_case_step("Verify all pods are healthy")
    HealthKeywords(ssh).validate_pods_health()


@mark.p2
def test_pod_writing_v1_cgroup_path_fails_gracefully(request: FixtureRequest) -> None:
    """Verify a privileged pod that writes to a cgroup v1 path fails and leaves the system healthy.

    The pod mounts /sys/fs/cgroup writable and tries to write cpu/cpu.shares, which exists only on
    cgroup v1. Does not test reading the v1 path.

    Preconditions:
        - The system is running cgroup v2

    Test Steps:
        1. Confirm the system is running cgroup v2
        2. Verify the cgroup v1 cpu.shares path does not exist on the host
        3. Record the active alarms before the pod is deployed
        4. Deploy the privileged pod that writes to the v1 path and wait for it to be Running
        5. Verify the pod log reports that the write failed
        6. Verify every node is Ready
        7. Verify no new alarm was raised

    Teardown:
        - Delete the test pod
        - Delete the uploaded pod YAML file

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    alarm_keywords = AlarmListKeywords(ssh)

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    CgroupKeywords(ssh).validate_cgroup_v2()

    get_logger().log_test_case_step(f"Verify the cgroup v1 path {V1_CPU_SHARES_PATH} does not exist on the host")
    validate_equals(FileKeywords(ssh).file_exists(V1_CPU_SHARES_PATH), False, f"{V1_CPU_SHARES_PATH} does not exist")

    def delete_pod_yaml() -> None:
        """Delete the uploaded pod YAML file."""
        get_logger().log_teardown_step("Delete uploaded pod YAML file")
        FileKeywords(ssh).delete_file(WRITE_POD_REMOTE_YAML)

    def delete_pod() -> None:
        """Delete the test pod."""
        get_logger().log_teardown_step(f"Delete pod '{WRITE_POD_NAME}'")
        KubectlDeletePodsKeywords(ssh).cleanup_pod(WRITE_POD_NAME, POD_NAMESPACE)

    # One resource per finalizer, registered before it is created. LIFO: the pod is deleted first, then the YAML file.
    request.addfinalizer(delete_pod_yaml)
    request.addfinalizer(delete_pod)

    get_logger().log_test_case_step("Record the active alarms before the pod is deployed")
    alarm_ids_before = alarm_keywords.get_alarm_list().alarms_id()
    get_logger().log_info(f"Active alarms before the pod is deployed: {alarm_ids_before}")

    get_logger().log_test_case_step("Deploy the privileged pod that writes to the cgroup v1 path and wait for it to be Running")
    FileKeywords(ssh).upload_file(get_stx_resource_path(WRITE_POD_YAML_RESOURCE), WRITE_POD_REMOTE_YAML)
    KubectlApplyPodsKeywords(ssh).apply_from_yaml(WRITE_POD_REMOTE_YAML, namespace=POD_NAMESPACE)
    KubectlGetPodsKeywords(ssh).wait_for_pod_status(WRITE_POD_NAME, "Running", POD_NAMESPACE, timeout=POD_RUNNING_TIMEOUT_SECONDS)

    get_logger().log_test_case_step("Verify the pod log reports that the write failed")
    logs_keywords = KubectlLogsKeywords(ssh)
    validate_str_contains_with_retry(
        lambda: logs_keywords.get_logs(WRITE_POD_NAME, POD_NAMESPACE),
        WRITE_POD_FAILED_MARKER,
        f"log of pod '{WRITE_POD_NAME}' contains '{WRITE_POD_FAILED_MARKER}'",
        timeout=POD_LOG_TIMEOUT_SECONDS,
        polling_sleep_time=POD_LOG_POLL_INTERVAL_SECONDS,
    )

    get_logger().log_test_case_step("Verify every node is Ready")
    KubectlNodesKeywords(ssh).validate_nodes_ready()

    get_logger().log_test_case_step("Verify no new alarm was raised")
    alarm_ids_after = alarm_keywords.get_alarm_list().alarms_id()
    get_logger().log_info(f"Active alarms after the pod ran: {alarm_ids_after}")
    validate_equals(AlarmListOutput.is_new_alarm_id_since(alarm_ids_before, alarm_ids_after), False, "No new alarms should be present")
