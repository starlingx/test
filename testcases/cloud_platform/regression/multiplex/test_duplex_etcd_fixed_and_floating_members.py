"""Verify a duplex system keeps two fixed etcd members and one floating member."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.kubernetes.etcd_keywords import EtcdKeywords


@mark.p2
@mark.lab_is_duplex
def test_duplex_etcd_fixed_and_floating_members() -> None:
    """Verify a duplex system keeps two fixed etcd members and one floating member.

    Preconditions:
        - Duplex system with both controllers unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check etcd has the two fixed members and the floating member
        2. Check every etcd member is healthy

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    etcd_keywords = EtcdKeywords(ssh_connection)

    get_logger().log_test_case_step("Check etcd has the two fixed members and the floating member")
    member_list = etcd_keywords.get_member_list(etcd_keywords.get_controller_endpoint("controller-0"))
    validate_equals(sorted(member.get_name() for member in member_list.get_members()), ["controller", "fixed-0", "fixed-1"], "etcd has the duplex members")

    get_logger().log_test_case_step("Check every etcd member is healthy")
    validate_equals(etcd_keywords.get_endpoint_health(member_list.get_client_urls()).get_healthy_count(), 3, "All etcd endpoints are healthy")
