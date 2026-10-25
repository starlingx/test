from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_list_contains
from keywords.cloud_platform.etcd.etcd_address_keywords import EtcdAddressKeywords
from keywords.cloud_platform.etcd.etcd_keywords import ETCD_EXPECTED_MEMBER_COUNT, EtcdKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.k8s.api_health.kube_api_health_keywords import KubeApiHealthKeywords
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

ETCD_RECOVERY_TIMEOUT = 120
CONTROLLER_REBOOT_TIMEOUT = 1800
API_RECOVERY_TIMEOUT = 300


def get_etcd_process_count(host_name: str) -> int:
    """
    Counts the etcd processes running on the given controller

    The active controller runs the floating etcd member next to its own fixed member, so it runs 2 etcd
    processes, while the standby controller only runs its fixed member. The count therefore shows which
    controller hosts the floating member.

    Args:
        host_name (str): the name of the controller

    Returns:
        int: the number of etcd processes running on the controller
    """
    host_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
    process_ids = PgrepKeywords(host_ssh).get_pids("-x etcd")
    get_logger().log_info(f"{host_name} runs {len(process_ids)} etcd processes: {process_ids}")
    return len(process_ids)


def cleanup_swact_back_to_initial_controller(initial_active_name: str) -> None:
    """
    Swacts back to the controller that was active when the test started

    The swact is skipped when that controller is already active. Otherwise the controller is waited for
    until it is available, and the wait fails the teardown when it does not come back, so that the next
    test does not start on a lab that is left on an unexpected controller.

    Args:
        initial_active_name (str): the name of the controller that was active when the test started
    """
    get_logger().log_teardown_step(f"Swact back to the initial active controller {initial_active_name}")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    # This connection is used across the SWACT, when the floating address starts answering with the other controller's host key.
    ssh_connection.set_accept_changed_host_key(True)
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    if host_list_keywords.get_active_controller().get_host_name() == initial_active_name:
        get_logger().log_info(f"{initial_active_name} is already the active controller, so no swact is needed")
        return

    host_list_keywords.wait_for_host_availability(initial_active_name, ["available"], timeout=CONTROLLER_REBOOT_TIMEOUT)
    SystemHostSwactKeywords(ssh_connection).host_swact()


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


@mark.p2
@mark.lab_has_standby_controller
def test_floating_etcd_member_migrates_across_swact(request: FixtureRequest):
    """
    Verifies that the floating etcd member migrates to the new active controller after a SWACT, maintaining a healthy 3-member cluster and an available Kubernetes API.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Record the original active controller and build the etcd endpoints

    Test Steps:
        1. Baseline: confirming 3 etcd members are healthy
        2. Baseline: confirming the floating etcd member runs on the active controller
        3. Performing system host-swact
        4. Verifying the floating etcd member moved to the new active controller
        5. Verifying 3 etcd members are healthy after SWACT
        6. Verifying Kubernetes API is available

    Teardown:
        - Swact back to the original active controller to restore the starting state
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    # This connection is used across the SWACT, when the floating address starts answering with the other controller's host key.
    active_ssh.set_accept_changed_host_key(True)
    original_active_name = SystemHostListKeywords(active_ssh).get_active_controller().get_host_name()
    original_standby_name = SystemHostListKeywords(active_ssh).get_standby_controller().get_host_name()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()

    request.addfinalizer(lambda: cleanup_swact_back_to_initial_controller(original_active_name))

    get_logger().log_test_case_step("Baseline: confirming 3 etcd members are healthy")
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    # The active controller runs the floating member and its own fixed member, the standby only its fixed member.
    get_logger().log_test_case_step("Baseline: confirming the floating etcd member runs on the active controller")
    validate_equals(get_etcd_process_count(original_active_name), 2, f"Validate that {original_active_name} runs the floating and its fixed etcd member before SWACT")
    validate_equals(get_etcd_process_count(original_standby_name), 1, f"Validate that {original_standby_name} runs only its fixed etcd member before SWACT")

    get_logger().log_test_case_step("Performing system host-swact")
    SystemHostSwactKeywords(active_ssh).host_swact()
    new_active_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Verifying the floating etcd member moved to the new active controller")
    validate_equals_with_retry(
        lambda: (get_etcd_process_count(original_standby_name), get_etcd_process_count(original_active_name)),
        (2, 1),
        f"Validate that the floating etcd member now runs on {original_standby_name} and no longer on {original_active_name}",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step("Verifying 3 etcd members are healthy after SWACT")
    EtcdKeywords(new_active_ssh, endpoints=endpoints).wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Verifying Kubernetes API is available")
    validate_equals_with_retry(
        lambda: KubeApiHealthKeywords(new_active_ssh).is_api_functional(),
        True,
        "Validate that the Kubernetes API is available after SWACT",
        timeout=API_RECOVERY_TIMEOUT,
    )
