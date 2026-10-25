from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than_or_equal
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.etcd.etcd_keywords import ETCD_EXPECTED_MEMBER_COUNT, EtcdKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords


class EtcdDestructiveTestKeywords(BaseKeyword):
    """
    Keywords for the checks that run before a test takes etcd members or controllers down
    """

    def __init__(self, ssh_connection: SSHConnection, endpoints: list[str]) -> None:
        """
        Initialize EtcdDestructiveTestKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the active controller.
            endpoints (list[str]): the client urls of every expected etcd member.
        """
        self.ssh_connection = ssh_connection
        self.endpoints = endpoints

    def validate_preconditions(self) -> None:
        """
        Validates that the system is healthy enough for a destructive test to be safe.

        A destructive test takes one controller or etcd member down. Starting from a degraded system would take etcd
        below quorum or leave a service group with no member at all, which stops the Kubernetes API and can need manual
        recovery. The checks therefore run before anything is stopped, so that a degraded system stops the test rather
        than being damaged by it.

        The conditions come from the preconditions of the test cases themselves: a healthy system with two controllers and a 3 member
        etcd cluster, both controllers unlocked, enabled and available.
        """
        for controller in SystemHostListKeywords(self.ssh_connection).get_controllers():
            host_state = f"{controller.get_administrative()}/{controller.get_operational()}/{controller.get_availability()}"
            get_logger().log_info(f"Precondition check - {controller.get_host_name()} is {host_state}")
            validate_equals(controller.is_host_healthy(), True, f"Validate that {controller.get_host_name()} is unlocked, enabled and available before it is taken down, it is {host_state}")

        etcd_keywords = EtcdKeywords(self.ssh_connection, endpoints=self.endpoints)
        started_member_count = len(etcd_keywords.get_member_list().get_started_members())
        validate_greater_than_or_equal(started_member_count, ETCD_EXPECTED_MEMBER_COUNT, f"Validate that the etcd cluster has {ETCD_EXPECTED_MEMBER_COUNT} started members before a member is taken down")
        validate_greater_than_or_equal(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, f"Validate that {ETCD_EXPECTED_MEMBER_COUNT} etcd endpoints are healthy before a member is taken down")
