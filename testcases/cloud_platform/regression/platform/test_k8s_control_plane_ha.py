from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_greater_than, validate_list_contains
from keywords.cloud_platform.etcd.etcd_address_keywords import EtcdAddressKeywords
from keywords.cloud_platform.etcd.etcd_keywords import ETCD_EXPECTED_MEMBER_COUNT, EtcdKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

ETCD_RECOVERY_TIMEOUT = 120


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_certificate_sans_include_all_controller_ips():
    """
    Verifies that the etcd server certificate includes SANs for the cluster-host floating address, both controller unit addresses, and 127.0.0.1.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Build the expected etcd endpoints for the system

    Test Steps:
        1. Read the etcd server certificate and parse Subject Alternative Names
        2. Verify SANs include the cluster-host floating address
        3. Verify SANs include both controller unit IP addresses
        4. Verify SANs include 127.0.0.1
        5. Verify etcd cluster is healthy

    Teardown:
        - None
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    cluster_host_addresses = EtcdAddressKeywords(active_ssh).get_cluster_host_addresses()
    endpoints = EtcdKeywords.build_endpoints(cluster_host_addresses.get_etcd_member_addresses())
    get_logger().log_info(f"The expected etcd endpoints of this system are {endpoints}")

    get_logger().log_test_case_step("Reading etcd server certificate and parsing SANs")
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    san_ips = [IPAddressKeywords.normalize_ip_address(ip) for ip in etcd_keywords.get_etcd_server_certificate_sans().get_ip_addresses()]
    get_logger().log_info(f"Certificate SAN IPs: {san_ips}")

    get_logger().log_test_case_step("Verifying SANs include cluster-host floating address")
    floating_addresses = cluster_host_addresses.get_floating_addresses()
    floating_in_sans = [address for address in floating_addresses if address in san_ips]
    validate_greater_than(len(floating_in_sans), 0, f"Validate that at least one cluster-host floating address of {floating_addresses} is in the certificate SANs {san_ips}")

    get_logger().log_test_case_step("Verifying SANs include both controller unit IPs")
    for controller_name, unit_addresses in cluster_host_addresses.get_unit_addresses_by_host():
        unit_in_sans = [address for address in unit_addresses if address in san_ips]
        validate_greater_than(len(unit_in_sans), 0, f"Validate that a {controller_name} unit address of {unit_addresses} is in the certificate SANs {san_ips}")

    get_logger().log_test_case_step("Verifying SANs include 127.0.0.1")
    validate_list_contains("127.0.0.1", san_ips, "Validate that 127.0.0.1 is in the certificate SANs")

    get_logger().log_test_case_step("Verifying etcd cluster is healthy")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)
