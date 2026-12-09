"""Verify Rook Ceph runs one monitor on every controller of a multiplex system."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.ceph.ceph_osd_keywords import CephOsdKeywords
from keywords.ceph.ceph_status_keywords import CephStatusKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.k8s.get_resource.kubectl_get_resource_keywords import KubectlGetResourceKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
@mark.lab_has_rook_ceph
def test_multiplex_rook_ceph_monitors() -> None:
    """Verify Rook Ceph runs one monitor on every controller of a multiplex system.

    Preconditions:
        - All three controllers are unlocked, enabled and available
        - The rook-ceph application is applied

    Setup:
        - None

    Test Steps:
        1. Check the Ceph health is OK
        2. Check Ceph has three monitors
        3. Check one monitor pod runs on every controller
        4. Check the OSDs of every controller are up
        5. Check the CephCluster resource is ready

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    expected_controllers = ["controller-0", "controller-1", "controller-2"]
    ceph_status_keywords = CephStatusKeywords(ssh_connection)

    get_logger().log_test_case_step("Check the Ceph health is OK")
    ceph_status_keywords.wait_for_ceph_health_status(True, timeout=600)

    get_logger().log_test_case_step("Check Ceph has three monitors")
    validate_equals(ceph_status_keywords.ceph_status().get_ceph_mon_count(), 3, "Ceph has three monitors")

    get_logger().log_test_case_step("Check one monitor pod runs on every controller")
    monitor_pods = KubectlGetPodsKeywords(ssh_connection).get_pods(namespace="rook-ceph", label="app=rook-ceph-mon").get_pods()
    validate_equals(sorted(pod.get_node() for pod in monitor_pods), expected_controllers, "One monitor pod runs on every controller")

    get_logger().log_test_case_step("Check the OSDs of every controller are up")
    osd_tree = CephOsdKeywords(ssh_connection).get_ceph_osd_tree()
    for host_name in expected_controllers:
        validate_equals(osd_tree.are_all_osds_up_for_host(host_name), True, f"{host_name} has OSDs and all of them are up")

    get_logger().log_test_case_step("Check the CephCluster resource is ready")
    phase = KubectlGetResourceKeywords(ssh_connection).get_resource_field("cephcluster", "", "{.items[*].status.phase}", "rook-ceph")
    validate_equals(phase.strip(), "Ready", "The CephCluster resource is ready")
