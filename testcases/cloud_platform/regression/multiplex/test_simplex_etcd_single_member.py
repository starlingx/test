"""Verify a simplex system runs a single etcd member."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.kubernetes.etcd_keywords import EtcdKeywords


@mark.p2
@mark.lab_is_simplex
def test_simplex_etcd_single_member() -> None:
    """Verify a simplex system runs a single etcd member.

    Preconditions:
        - Simplex system with controller-0 unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check etcd has one member and it is healthy

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    etcd_keywords = EtcdKeywords(ssh_connection)

    get_logger().log_test_case_step("Check etcd has one member and it is healthy")
    member_list = etcd_keywords.get_member_list(etcd_keywords.get_controller_endpoint("controller-0"))
    validate_equals(len(member_list.get_members()), 1, "etcd has one member")
    validate_equals(etcd_keywords.get_endpoint_health(member_list.get_client_urls()).get_healthy_count(), 1, "The etcd member is healthy")
