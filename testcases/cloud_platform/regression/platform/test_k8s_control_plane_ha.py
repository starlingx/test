import time
from urllib.parse import urlparse

import yaml
from pytest import FixtureRequest, mark

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import (
    validate_equals,
    validate_equals_with_retry,
    validate_greater_than,
    validate_greater_than_with_retry,
    validate_list_contains,
    validate_not_equals,
    validate_not_none,
    validate_str_contains,
)
from keywords.cloud_platform.etcd.etcd_address_keywords import EtcdAddressKeywords
from keywords.cloud_platform.etcd.etcd_destructive_test_keywords import EtcdDestructiveTestKeywords
from keywords.cloud_platform.etcd.etcd_fixed_member_keywords import EtcdFixedMemberKeywords
from keywords.cloud_platform.etcd.etcd_keywords import ETCD_CA_CERT_PATH, ETCD_CLIENT_CERT_PATH, ETCD_CLIENT_KEY_PATH, ETCD_CLIENT_PORT, ETCD_EXPECTED_MEMBER_COUNT, EtcdKeywords
from keywords.cloud_platform.etcd.etcd_mtls_probe_keywords import EtcdMtlsProbeKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.fault_management.alarms.objects.alarm_list_object import AlarmListObject
from keywords.cloud_platform.haproxy.haproxy_config_keywords import HaproxyConfigKeywords
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_controller_health_keywords import SystemHostControllerHealthKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.api_health.kube_api_health_keywords import KubeApiHealthKeywords
from keywords.k8s.apiserver.kube_apiserver_keywords import KUBE_APISERVER_DIRECT_PORT, KubeApiserverKeywords
from keywords.k8s.configmap.kubectl_get_configmap_keywords import KubectlGetConfigmapKeywords
from keywords.k8s.deployments.kubectl_create_deployments_keywords import KubectlCreateDeploymentsKeywords
from keywords.k8s.deployments.kubectl_delete_deployments_keywords import KubectlDeleteDeploymentsKeywords
from keywords.k8s.deployments.kubectl_get_deployments_keywords import KubectlGetDeploymentsKeywords
from keywords.k8s.deployments.kubectl_patch_deployments_keywords import KubectlPatchDeploymentsKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.raw_metrics.kubectl_get_raw_metrics_keywords import KubectlGetRawMetricsKeywords
from keywords.linux.containerd.containerd_config_keywords import ContainerdConfigKeywords
from keywords.linux.drbd.drbd_keywords import DrbdKeywords
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords
from keywords.linux.ss.ss_keywords import SsKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

ADMIN_CONF_PATH = "/etc/kubernetes/admin.conf"
# A compute has no admin.conf. Its kubelet reaches the kube-apiserver through the server of kubelet.conf.
KUBELET_CONF_PATH = "/etc/kubernetes/kubelet.conf"
KUBEADM_CONFIG_CONFIGMAP = "kubeadm-config"
KUBEADM_CONFIG_NAMESPACE = "kube-system"
KUBEADM_CONFIG_DATA_KEY = "ClusterConfiguration"
ETCD_RECOVERY_TIMEOUT = 120
ETCD_QUORUM_MEMBER_COUNT = 2
# Recovering from a full quorum loss (two fixed members stopped at once) takes longer than a
# single-member restart, because both members must rejoin and re-sync, so a larger timeout is
# used for that specific recovery.
ETCD_FULL_QUORUM_RECOVERY_TIMEOUT = 300
CONTROLLER_REBOOT_TIMEOUT = 1800
SWACT_TIMEOUT = 300
WORKLOAD_TEST_REPLICAS = 3
ETCD_FIXED_DATA_DIR = "/opt/etcd-fixed/"
ETCD_FLOATING_DATA_DIR = "/opt/etcd/"
ETCD_DRBD_RESOURCE_NAME = "drbd-etcd"
API_REQUEST_COUNT = 100
API_RECOVERY_TIMEOUT = 300
HAPROXY_LOAD_BALANCER_PORT = 6443
HAPROXY_SERVICE_NAME = "haproxy"
KUBE_APISERVER_POD_LABEL = "component=kube-apiserver"
WILDCARD_LISTEN_ADDRESSES = ("0.0.0.0", "::", "*")
HAPROXY_HEALTH_CHECK_INTERVAL = 15
HAPROXY_FAILOVER_TIMEOUT = 30
SWACT_CYCLES = 3
ALARM_850_003 = "850.003"
ETCD_EVENTS_CONFIG_PATH = "/etc/fm/events.yaml"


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
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    if host_list_keywords.get_active_controller().get_host_name() == initial_active_name:
        get_logger().log_info(f"{initial_active_name} is already the active controller, so no swact is needed")
        return

    host_list_keywords.wait_for_host_availability(initial_active_name, ["available"], timeout=CONTROLLER_REBOOT_TIMEOUT)
    SystemHostSwactKeywords(ssh_connection).host_swact()


def cleanup_etcd_key(endpoints: list[str], key: str) -> None:
    """
    Deletes a test key from etcd and fails the teardown when the key was not deleted

    The finalizer is only registered once the key was written, so exactly one key is expected to be deleted.
    Any other count means the key was lost or left behind.

    Args:
        endpoints (list[str]): the client urls of every expected etcd member
        key (str): the key to delete
    """
    get_logger().log_teardown_step(f"Delete test key {key} from etcd")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    deleted_count = EtcdKeywords(ssh_connection, endpoints=endpoints).delete(key)
    validate_equals(deleted_count, 1, f"Validate that the test key {key} was deleted from etcd")


def get_kubeconfig_server_url(ssh_connection: SSHConnection, host_name: str, kubeconfig_path: str) -> str:
    """
    Gets the 'server' URL that a kubeconfig file uses to reach the kube-apiserver on the given host

    Args:
        ssh_connection (SSHConnection): the ssh connection to the host
        host_name (str): the name of the host, used for logging purposes
        kubeconfig_path (str): the kubeconfig file to read, for example admin.conf on a controller or kubelet.conf on a compute

    Returns:
        str: the server URL configured in the kubeconfig file
    """
    # The file is read through the non interactive sudo path. The interactive one returns the login banner, the prompt
    # and the sudo password prompt together with the file, which the yaml parser cannot read. A kubeconfig embeds its
    # certificates and is a few kilobytes, so the 1 MiB limit only guards against reading a wrong file.
    kubeconfig_content = FileKeywords(ssh_connection).read_file_patterns([kubeconfig_path], max_file_bytes=1048576, use_sudo=True).get_file_content(kubeconfig_path)
    kubeconfig = yaml.safe_load(kubeconfig_content)
    clusters = kubeconfig["clusters"]
    validate_equals(len(clusters), 1, f"Validate that a single cluster entry was found in {kubeconfig_path} on {host_name}")
    server_url = clusters[0]["cluster"]["server"]
    get_logger().log_info(f"{host_name} - {kubeconfig_path} server entry is {server_url}")
    return server_url


def validate_server_url_is_load_balancer(server_url: str, expected_addresses: list[str], host_name: str) -> None:
    """
    Validates that the given admin.conf server URL points to the HAProxy load balancer

    The scheme, the address and the port are validated in that order, and the first one that is wrong
    fails the validation with a message that names the host and the part of the URL that is wrong.

    Args:
        server_url (str): the server URL taken from admin.conf
        expected_addresses (list[str]): the cluster-host floating addresses the load balancer listens on
        host_name (str): the name of the host, used for logging purposes
    """
    parsed_url = urlparse(server_url)
    validate_equals(parsed_url.scheme, "https", f"Validate that the {host_name} server URL uses https")
    validate_list_contains(IPAddressKeywords.normalize_ip_address(parsed_url.hostname), expected_addresses, f"Validate that the {host_name} server URL uses the cluster-host floating address")
    validate_equals(parsed_url.port, HAPROXY_LOAD_BALANCER_PORT, f"Validate that the {host_name} server URL uses the HAProxy load balancer port")


def get_etcd_endpoints_from_kubeadm_config(ssh_connection: SSHConnection) -> list[str]:
    """
    Gets the etcd external endpoints configured in the kubeadm-config ConfigMap

    The kubeadm-config ConfigMap has a 'ClusterConfiguration' data key that contains YAML with the
    etcd configuration. The etcd.external.endpoints field lists the URLs that kube-apiserver uses
    to reach the etcd cluster.

    Args:
        ssh_connection (SSHConnection): the ssh connection to the active controller

    Returns:
        list[str]: the etcd endpoint URLs from the kubeadm ClusterConfiguration
    """
    configmap_output = KubectlGetConfigmapKeywords(ssh_connection).get_configmap(KUBEADM_CONFIG_CONFIGMAP, KUBEADM_CONFIG_NAMESPACE)
    configmap = configmap_output.get_configmap()
    cluster_config_yaml = configmap.get_data_value(KUBEADM_CONFIG_DATA_KEY)
    validate_not_none(
        cluster_config_yaml,
        f"Validate that the {KUBEADM_CONFIG_DATA_KEY} key exists in the {KUBEADM_CONFIG_CONFIGMAP} ConfigMap",
    )
    cluster_config = yaml.safe_load(cluster_config_yaml)
    etcd_config = cluster_config.get("etcd", {})
    external_config = etcd_config.get("external", {})
    endpoints = external_config.get("endpoints", [])
    get_logger().log_info(f"Etcd.external.endpoints from kubeadm-config: {endpoints}")
    return endpoints


def extract_addresses_from_etcd_endpoints(endpoints: list[str]) -> list[str]:
    """
    Extracts and normalizes the IP addresses from a list of etcd endpoint URLs

    Each endpoint URL is of the form 'https://<address>:<port>'. The address is extracted using
    urlparse so that bracket notation for IPv6 is handled correctly.

    Args:
        endpoints (list[str]): the etcd endpoint URLs

    Returns:
        list[str]: the normalized IP addresses found in the endpoint URLs
    """
    addresses = []
    for endpoint in endpoints:
        parsed = urlparse(endpoint)
        if parsed.hostname:
            addresses.append(IPAddressKeywords.normalize_ip_address(parsed.hostname))
    return addresses


def force_reboot_controller(host_name: str) -> int:
    """
    Force reboots the given controller to simulate an uncontrolled loss of the host

    'reboot -f' does not shut the services down cleanly, which is what makes it stand in
    for a power failure or a crash.

    The reboot is started by a transient systemd timer 2 seconds later, so the command returns
    before the host goes down. Running 'reboot -f' directly drops the connection in the middle of
    the command, and the SSH layer then reconnects and sends it again. That reboots the host a
    second time and only returns once the host is back, so the checks that are meant to run
    during the outage would run after it.

    Args:
        host_name (str): the name of the controller to force reboot

    Returns:
        int: the uptime of the host before the reboot, used later to confirm that it did reboot
    """
    active_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    previous_uptime = SystemHostListKeywords(active_controller_ssh).get_uptime(host_name)
    get_logger().log_info(f"Force rebooting {host_name}, its uptime before the reboot is {previous_uptime}")
    host_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
    host_ssh.send_as_sudo("systemd-run --on-active=2 --collect --unit=ha-test-force-reboot /usr/sbin/reboot -f")
    SystemHostRebootKeywords(host_ssh).validate_success_return_code(host_ssh)
    return previous_uptime


def get_active_controller_name_or_none(ssh_connection: SSHConnection) -> str | None:
    """
    Reads the host name of the active controller, or None while the system cannot answer yet

    During and shortly after a controller outage the service manager can be transitioning, so 'system host-list'
    can fail for a short time. The failure is reported as None, so that the caller polls with validate_equals_with_retry.
    A non zero return code of 'system host-list' is raised by validate_success_return_code as an AssertionError, so that
    error is treated the same way as a lost connection.

    Args:
        ssh_connection (SSHConnection): the ssh connection to a reachable controller

    Returns:
        str | None: the host name of the active controller, or None when it cannot be read yet
    """
    try:
        return SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    except (AssertionError, KeywordException, OSError) as exception:
        get_logger().log_info(f"The active controller cannot be read yet: {exception}")
        return None


def cleanup_deployment_by_name(deployment_name: str) -> None:
    """
    Deletes a test deployment from the cluster if it exists

    Args:
        deployment_name (str): the name of the deployment to delete

    Returns: None
    """
    get_logger().log_teardown_step(f"Delete test deployment {deployment_name}")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    KubectlDeleteDeploymentsKeywords(ssh_connection).cleanup_deployment(deployment_name)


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


@mark.p2
@mark.lab_has_standby_controller
def test_repeated_swact_committed_write_survival(request: FixtureRequest):
    """
    Verifies that committed etcd writes survive repeated SWACT cycles, with the cluster remaining healthy and no alarms raised.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Record the baseline alarms and build the etcd endpoints

    Test Steps:
        1. Writing test key into etcd
        2. Performing SWACT, then validating the test key and the etcd member health, once per cycle (3 cycles)
        3. Final validation: no new alarms and all members healthy

    Teardown:
        - Delete the test key written into etcd
        - Swact back to the initial active controller if it is no longer the active one
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()

    # The alarms already raised before the test starts are recorded, so the final check asks for
    # no new alarm rather than a completely alarm free system, which would fail on a lab that was
    # already carrying an unrelated alarm (for example a minor NTP reachability alarm).
    # An alarm is identified by its ID together with the entity it was raised on, because the same ID
    # can be raised on a different entity and that must count as a new alarm.
    baseline_alarms = {(alarm.get_alarm_id(), alarm.get_entity_id()) for alarm in AlarmListKeywords(active_ssh).alarm_list()}
    get_logger().log_info(f"The alarms already raised before the test starts are {sorted(baseline_alarms)}")
    initial_active_name = SystemHostListKeywords(active_ssh).get_active_controller().get_host_name()
    test_key = "/ha-test/swact-survival"
    test_value = f"swact-survival-{int(time.time())}"

    # An odd number of SWACT cycles leaves the opposite controller active, so the lab is returned to the
    # controller that was active when the test started. The key is deleted by its own finalizer, which is
    # registered once the key is written.
    request.addfinalizer(lambda: cleanup_swact_back_to_initial_controller(initial_active_name))

    get_logger().log_test_case_step("Writing test key into etcd")
    EtcdKeywords(active_ssh, endpoints=endpoints).put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))
    for cycle in range(SWACT_CYCLES):
        get_logger().log_test_case_step(f"SWACT cycle {cycle + 1}/{SWACT_CYCLES}: performing SWACT")
        current_ssh = LabConnectionKeywords().get_active_controller_ssh()
        SystemHostSwactKeywords(current_ssh).host_swact()
        new_ssh = LabConnectionKeywords().get_active_controller_ssh()
        observed_value = EtcdKeywords(new_ssh, endpoints=endpoints).get(test_key)
        validate_equals(observed_value, test_value, f"Validate that test key is unchanged after SWACT cycle {cycle + 1}")
        EtcdKeywords(new_ssh, endpoints=endpoints).wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Final validation: no new alarms and all members healthy")
    final_ssh = LabConnectionKeywords().get_active_controller_ssh()

    def _new_alarms() -> list:
        final_alarms = {(alarm.get_alarm_id(), alarm.get_entity_id()) for alarm in AlarmListKeywords(final_ssh).alarm_list()}
        return sorted(final_alarms - baseline_alarms)

    # Transient alarms raised by the last SWACT are given time to clear, so the check polls until no new alarm remains.
    validate_equals_with_retry(
        _new_alarms,
        [],
        f"Validate that no new alarm was raised by {SWACT_CYCLES} SWACT cycles, the alarms before the test were {sorted(baseline_alarms)}",
        timeout=API_RECOVERY_TIMEOUT,
        polling_sleep_time=15,
    )
    EtcdKeywords(final_ssh, endpoints=endpoints).wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_cluster_health_reflects_member_state(request: FixtureRequest) -> None:
    """
    Verifies that the etcd cluster health reflects member state: healthy when all 3 members are operational and not-healthy when a member is degraded.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the etcd endpoints for the system
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify all etcd members are healthy
        2. Stop etcd member fixed-1 to degrade the cluster
        3. Verify exactly one etcd member is reported not healthy while fixed-1 is down
        4. Start etcd member fixed-1 again
        5. Verify all etcd members are healthy after the recovery

    Teardown:
        - Restart the stopped etcd member so the cluster is left healthy
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    # Each fixed member runs on its own controller, so the keywords act through a connection to the controller that
    # hosts fixed-1. That controller is read from the member list while the cluster is healthy.
    fixed_1_host_name = etcd_keywords.get_member_list().get_fixed_member_host_name(1, EtcdAddressKeywords(active_ssh).get_cluster_host_addresses())
    fixed_member_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(fixed_1_host_name))

    # Safety net: if the test fails before its explicit recovery step runs, make sure fixed-1 is
    # started again so the cluster is not left degraded on the lab.
    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure etcd member fixed-1 is started")
        fixed_member_keywords.start_fixed_member()
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_ensure_fixed_member_started)

    get_logger().log_test_case_step("Confirming the etcd cluster is healthy")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, "Validate that all etcd members are healthy")

    get_logger().log_test_case_step("Stopping etcd member fixed-1 to degrade the cluster")
    fixed_member_keywords.stop_fixed_member()

    get_logger().log_test_case_step("Confirming the etcd cluster reports exactly one member not healthy while the member is down")
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        ETCD_EXPECTED_MEMBER_COUNT - 1,
        f"Validate that {ETCD_EXPECTED_MEMBER_COUNT - 1} etcd members are healthy when one member is degraded",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )

    get_logger().log_test_case_step("Recovering etcd member fixed-1")
    fixed_member_keywords.start_fixed_member()
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Confirming the etcd cluster is healthy again after recovery")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, "Validate that all etcd members are healthy again after recovery")


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_alarm_850003_raised_on_degraded_cluster(request: FixtureRequest):
    """
    Verifies that alarm 850.003 is raised when an etcd member is stopped and clears after recovery.

    The alarm must have major severity while the member is down, and it must clear automatically once
    the member is started again.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Platform fault-management events configuration is present

    Setup:
        - Establish an SSH connection to the active controller
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify 850.003 is defined in the events configuration
        2. Verify no 850.003 alarm is active at baseline
        3. Stop fixed-1 and wait for alarm 850.003 to be raised
        4. Verify the alarm severity is major
        5. Start fixed-1 again
        6. Verify alarm 850.003 clears

    Teardown:
        - Restart the stopped etcd member and wait for the etcd cluster to be healthy
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()
    alarm_keywords = AlarmListKeywords(active_ssh)
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    # Each fixed member runs on its own controller, so the keywords act through a connection to the controller that
    # hosts fixed-1. That controller is read from the member list while the cluster is healthy.
    fixed_1_host_name = etcd_keywords.get_member_list().get_fixed_member_host_name(1, EtcdAddressKeywords(active_ssh).get_cluster_host_addresses())
    fixed_member_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(fixed_1_host_name))
    expected_alarm = AlarmListObject()
    expected_alarm.set_alarm_id(ALARM_850_003)

    # Safety net: if the test fails before its explicit recovery step runs, make sure fixed-1 is
    # started again so the cluster is not left degraded on the lab. Starting a member that is
    # already running is not an error, so this also runs after the explicit recovery step.
    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure etcd member fixed-1 is started and the cluster is healthy")
        fixed_member_keywords.start_fixed_member()
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_ensure_fixed_member_started)

    get_logger().log_test_case_step("Verifying 850.003 is defined in events configuration")
    events_config = FileKeywords(active_ssh).grep_file_with_sudo(ETCD_EVENTS_CONFIG_PATH, ALARM_850_003)
    validate_str_contains(events_config, ALARM_850_003, f"Validate that alarm {ALARM_850_003} is defined in {ETCD_EVENTS_CONFIG_PATH}")

    get_logger().log_test_case_step("Baseline: confirming no 850.003 alarm active")
    validate_equals(alarm_keywords.is_alarm_present(ALARM_850_003), False, "Validate that no 850.003 alarm is active at baseline")

    get_logger().log_test_case_step("Stopping etcd member fixed-1 and waiting for alarm 850.003 to be raised")
    fixed_member_keywords.stop_fixed_member()
    raised_alarms = alarm_keywords.wait_for_alarms_to_appear([expected_alarm])

    get_logger().log_test_case_step("Verifying alarm severity is major")
    validate_greater_than(len(raised_alarms), 0, "Validate that alarm 850.003 was raised before checking its severity")
    validate_equals(raised_alarms[0].get_severity().lower(), "major", "Validate that alarm 850.003 has major severity")

    get_logger().log_test_case_step("Recovering etcd member fixed-1")
    fixed_member_keywords.start_fixed_member()

    get_logger().log_test_case_step("Verifying alarm 850.003 clears after recovery")
    alarm_keywords.wait_for_alarms_cleared([expected_alarm])


@mark.p2
@mark.lab_has_standby_controller
def test_three_member_etcd_cluster_is_healthy_and_fault_tolerant(request: FixtureRequest) -> None:
    """
    Validates that the etcd cluster is formed with 3 members and that all members are healthy,
    consistent, and fault-tolerant against the loss of a single member.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the etcd endpoints for the system
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify all 3 etcd endpoints are healthy before the test
        2. Verify the cluster has 3 started members
        3. Verify all 3 endpoints still report healthy
        4. Write a key through one endpoint and verify every endpoint returns the same value
        5. Stop fixed-1, verify 2 endpoints stay healthy, etcd serves reads and writes and the Kubernetes API is functional
        6. Start fixed-1 and verify all 3 endpoints are healthy again

    Teardown:
        - Restart the stopped fixed member and remove the test key
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(ssh_connection).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(ssh_connection, endpoints).validate_preconditions()
    etcd_keywords = EtcdKeywords(ssh_connection, endpoints=endpoints)
    # Each fixed member runs on its own controller, so the keywords act through a connection to the controller that
    # hosts fixed-1. That controller is read from the member list while the cluster is healthy.
    fixed_1_host_name = etcd_keywords.get_member_list().get_fixed_member_host_name(1, EtcdAddressKeywords(ssh_connection).get_cluster_host_addresses())
    fixed_member_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(fixed_1_host_name))
    test_key = "/ha-test/three-member-cluster"
    test_value = f"three-member-{int(time.time())}"
    fault_key = "/ha-test/fault-tolerance"
    fault_value = f"fault-{int(time.time())}"

    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure fixed-1 is started")
        fixed_member_keywords.start_fixed_member()
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_ensure_fixed_member_started)

    get_logger().log_test_case_step("Confirming existing etcd cluster state and health")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, f"Validate that all {ETCD_EXPECTED_MEMBER_COUNT} etcd endpoints are healthy before the test")

    get_logger().log_test_case_step("Verifying the cluster has 3 members")
    members = etcd_keywords.get_member_list()
    started_members = members.get_started_members()
    validate_equals(
        len(started_members),
        ETCD_EXPECTED_MEMBER_COUNT,
        f"Validate that etcd cluster has {ETCD_EXPECTED_MEMBER_COUNT} started members, found {len(started_members)}",
    )

    get_logger().log_test_case_step("Validating cluster health across all 3 members")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, f"Validate that all {ETCD_EXPECTED_MEMBER_COUNT} endpoints are healthy")

    get_logger().log_test_case_step("Confirming consistent data across all members")
    etcd_first = EtcdKeywords(ssh_connection, endpoints=[endpoints[0]])
    etcd_first.put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))
    for i, endpoint in enumerate(endpoints):
        validate_equals_with_retry(
            lambda endpoint=endpoint: EtcdKeywords(ssh_connection, endpoints=[endpoint]).get(test_key),
            test_value,
            f"Validate that endpoint {i} ({endpoint}) returns the value written via endpoint 0",
            timeout=ETCD_RECOVERY_TIMEOUT,
        )

    get_logger().log_test_case_step("Stopping fixed-1 and verifying fault tolerance")
    fixed_member_keywords.stop_fixed_member()
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        ETCD_QUORUM_MEMBER_COUNT,
        f"Validate that exactly {ETCD_QUORUM_MEMBER_COUNT} etcd endpoints stay healthy after stopping fixed-1",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )
    etcd_keywords.put(fault_key, fault_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, fault_key))
    read_back = etcd_keywords.get(fault_key)
    validate_equals(read_back, fault_value, "Validate that etcd serves read/write with one member down")
    api_ok = KubeApiHealthKeywords(ssh_connection).is_api_functional()
    validate_equals(api_ok, True, "Validate that Kubernetes API is functional with one etcd member stopped")

    get_logger().log_test_case_step("Restarting fixed-1 and verifying full recovery")
    fixed_member_keywords.start_fixed_member()
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_haproxy_backend_configuration_dual_apiserver(request: FixtureRequest):
    """
    Validates that HAProxy is configured with both kube-apiserver endpoints as backends and that the API keeps working after one backend process is killed.

    The standby kube-apiserver is killed and restarted by kubelet within seconds, so the test shows that the API is
    reachable through HAProxy after the kill and that the backend is listening again afterwards. It does not read the
    backend state that HAProxy itself reports.

    Preconditions:
        - Healthy AIO-DX system with HAProxy load balancing both kube-apiservers

    Setup:
        - Establish an SSH connection to the active and standby controllers
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify the HAProxy configuration has a backend server line for each controller
        2. Verify kube-apiserver is listening on both controllers
        3. Verify kubectl commands work through HAProxy
        4. Kill kube-apiserver on the standby controller
        5. Verify kubectl keeps working after the kill
        6. Verify the killed kube-apiserver process was replaced
        7. Wait for kube-apiserver to listen again so that HAProxy can re-add it
        8. Verify every backend server line enables health checks with an interval and a rise or fall threshold

    Teardown:
        - Wait for the standby kube-apiserver to be running again
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    address_keywords = EtcdAddressKeywords(ssh_connection)
    endpoints = address_keywords.get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(ssh_connection, endpoints).validate_preconditions()
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    active_name = host_list_keywords.get_active_controller().get_host_name()
    standby_name = host_list_keywords.get_standby_controller().get_host_name()
    standby_ssh = LabConnectionKeywords().get_ssh_for_hostname(standby_name)
    cluster_host_addresses = address_keywords.get_cluster_host_addresses()
    active_addresses = cluster_host_addresses.get_unit_addresses(active_name)
    standby_addresses = cluster_host_addresses.get_unit_addresses(standby_name)

    get_logger().log_test_case_step("Verifying HAProxy configuration includes both kube-apiserver endpoints")
    haproxy_config = HaproxyConfigKeywords(ssh_connection).get_config()
    active_servers = haproxy_config.get_servers_with_addresses(active_addresses)
    standby_servers = haproxy_config.get_servers_with_addresses(standby_addresses)
    validate_greater_than(len(active_servers), 0, f"Validate that HAProxy has a backend server line for {active_name} unit address {active_addresses}")
    validate_greater_than(len(standby_servers), 0, f"Validate that HAProxy has a backend server line for {standby_name} unit address {standby_addresses}")

    get_logger().log_test_case_step("Confirming kube-apiserver is listening on both controllers")
    validate_equals(KubeApiserverKeywords(ssh_connection).is_listening(active_name), True, f"Validate kube-apiserver listening on {active_name}")
    validate_equals(KubeApiserverKeywords(standby_ssh).is_listening(standby_name), True, f"Validate kube-apiserver listening on {standby_name}")

    get_logger().log_test_case_step("Validating kubectl commands routed through HAProxy")
    validate_equals(KubeApiHealthKeywords(ssh_connection).is_api_functional(), True, "Validate that kubectl commands succeed through HAProxy")

    # kubelet restarts the killed static pod on its own, so the teardown waits for the standby kube-apiserver to be
    # running again rather than restarting it. This leaves the lab healthy even when a validation below fails.
    def _wait_for_apiserver_running() -> None:
        get_logger().log_teardown_step("Wait for the standby kube-apiserver to be running again")
        validate_equals_with_retry(
            lambda: KubeApiserverKeywords(standby_ssh).is_process_running(),
            True,
            f"Validate that kube-apiserver is running again on {standby_name} after the test",
            timeout=ETCD_RECOVERY_TIMEOUT,
            polling_sleep_time=10,
        )

    request.addfinalizer(_wait_for_apiserver_running)

    get_logger().log_test_case_step(f"Killing kube-apiserver on {standby_name}")
    pre_kill_pid = KubeApiserverKeywords(standby_ssh).get_process_pid()
    get_logger().log_info(f"Kube-apiserver PID before kill: {pre_kill_pid}")
    validate_not_equals(pre_kill_pid, "", f"Validate that kube-apiserver was running on {standby_name} before it was killed")
    KubeApiserverKeywords(standby_ssh).kill_process()

    # The call is retried until the timeout, because HAProxy can keep routing requests to the killed backend until its
    # health check marks it down. kubelet restarts kube-apiserver within seconds, so this shows that the API is
    # reachable after the kill. It cannot tell whether the request was served by the surviving backend or by the
    # restarted one.
    get_logger().log_test_case_step("Verifying kubectl keeps working after the standby kube-apiserver was killed")
    validate_equals_with_retry(
        lambda: KubeApiHealthKeywords(ssh_connection).is_api_functional(),
        True,
        f"Validate that the Kubernetes API is functional after the {standby_name} kube-apiserver was killed",
        timeout=HAPROXY_FAILOVER_TIMEOUT,
        polling_sleep_time=2,
    )

    # The restart itself is checked further below, once the kube-apiserver is listening again.
    get_logger().log_test_case_step(f"Verifying the killed kube-apiserver process {pre_kill_pid} on {standby_name} was replaced")
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).get_process_pid() != pre_kill_pid,
        True,
        f"Validate that kube-apiserver on {standby_name} no longer runs with the killed process id {pre_kill_pid}",
        timeout=HAPROXY_FAILOVER_TIMEOUT,
        polling_sleep_time=2,
    )

    get_logger().log_test_case_step("Waiting for apiserver to restart and HAProxy to re-add it")
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).is_listening(standby_name),
        True,
        f"Validate that kube-apiserver restarted on {standby_name} and HAProxy can re-add it",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    # Poll until the API is functional again through HAProxy, which replaces a fixed
    # health-check-interval sleep with a condition-driven wait for the re-added backend.
    validate_equals_with_retry(
        lambda: KubeApiHealthKeywords(ssh_connection).is_api_functional(),
        True,
        "Validate that API is fully functional after backend recovery",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=HAPROXY_HEALTH_CHECK_INTERVAL,
    )

    get_logger().log_test_case_step("Verifying health check configuration in haproxy.cfg")
    for server in active_servers + standby_servers:
        server_options = server.get_options()
        validate_list_contains("check", server_options, f"Validate that the HAProxy backend line '{server}' enables health checks")
        validate_list_contains("inter", server_options, f"Validate that the HAProxy backend line '{server}' sets the health check interval")
        rise_or_fall_options = [option for option in server_options if option in ("rise", "fall")]
        validate_greater_than(len(rise_or_fall_options), 0, f"Validate that the HAProxy backend line '{server}' sets the rise or fall health check threshold")


@mark.p1
@mark.lab_has_standby_controller
def test_admin_conf_uses_haproxy_load_balancer_address() -> None:
    """
    Test case to validate that admin.conf points at the HAProxy load balancer instead of a single kube-apiserver

    On an active/active control plane, HAProxy runs on the active controller and spreads the API requests
    over the kube-apiserver instances of both controllers. For that to happen, kubectl must reach the cluster
    through the load balancer address rather than through the address of one specific kube-apiserver.

    Preconditions:
        - Healthy system with two controllers (AIO-DX or standard, with or without workers) and HAProxy load balancing the kube-apiservers

    Setup:
        - Establish an SSH connection to the active controller
        - Collect the cluster-host floating addresses

    Test Steps:
        1. Verify the admin.conf server URL of each controller is the HAProxy load balancer address and is the same on both
        2. Verify kubectl reaches the cluster through the load balancer from each controller and lists every node as Ready

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    expected_addresses = EtcdAddressKeywords(ssh_connection).get_cluster_host_addresses().get_floating_addresses()
    controllers = SystemHostListKeywords(ssh_connection).get_system_host_list().get_controllers()

    server_urls = {}
    for controller in controllers:
        host_name = controller.get_host_name()
        get_logger().log_test_case_step(f"Validating the {ADMIN_CONF_PATH} server entry on {host_name}")
        controller_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        server_urls[host_name] = get_kubeconfig_server_url(controller_ssh, host_name, ADMIN_CONF_PATH)
        validate_server_url_is_load_balancer(server_urls[host_name], expected_addresses, host_name)

    # The load balancer address must not depend on which controller is currently active.
    unique_server_urls = set(server_urls.values())
    validate_equals(len(unique_server_urls), 1, f"Validate that every controller uses the same server URL, found {server_urls}")

    expected_node_names = [controller.get_host_name() for controller in controllers]
    for controller in controllers:
        host_name = controller.get_host_name()
        get_logger().log_test_case_step(f"Validating that kubectl reaches the cluster through the load balancer from {host_name}")
        controller_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        # Query nodes from this controller through its own admin.conf. openrc is not sourced, so the
        # standby controller does not print the "credentials can only be loaded from the active
        # controller" banner, and kubectl only needs the KUBECONFIG that admin.conf provides.
        nodes = KubectlNodesKeywords(controller_ssh, ADMIN_CONF_PATH, use_openrc=False).get_kubectl_nodes().get_nodes()
        node_names = [node.get_name() for node in nodes]
        for expected_node_name in expected_node_names:
            validate_list_contains(expected_node_name, node_names, f"Validate that {expected_node_name} is listed by kubectl on {host_name}")

        for node in nodes:
            validate_equals(node.get_status(), "Ready", f"Validate that node {node.get_name()} is Ready when queried from {host_name}")


@mark.p1
@mark.lab_has_standby_controller
@mark.lab_has_compute
def test_compute_kubelet_uses_cluster_host_floating_address() -> None:
    """
    Test case to validate that the kubelet of each compute reaches the kube-apiserver through the cluster-host floating address

    A compute has no admin.conf, and its kubelet reaches the kube-apiserver through the server of kubelet.conf.
    That server has to be the cluster-host floating address, which follows the active controller, rather than the
    address of one controller, so that the compute keeps reaching the API after a swact or the loss of a controller.
    The port is not validated, because the kubelet of a compute uses the kube-apiserver port rather than the HAProxy
    load balancer port that admin.conf uses on a controller.

    Preconditions:
        - Healthy system with two controllers and at least one compute

    Setup:
        - Establish an SSH connection to the active controller
        - Collect the cluster-host floating addresses

    Test Steps:
        1. Verify the kubelet.conf server URL of each compute uses https and the cluster-host floating address

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    expected_addresses = EtcdAddressKeywords(ssh_connection).get_cluster_host_addresses().get_floating_addresses()
    computes = SystemHostListKeywords(ssh_connection).get_system_host_list().get_computes()

    for compute in computes:
        host_name = compute.get_host_name()
        get_logger().log_test_case_step(f"Validating the {KUBELET_CONF_PATH} server entry on {host_name}")
        compute_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        server_url = urlparse(get_kubeconfig_server_url(compute_ssh, host_name, KUBELET_CONF_PATH))
        validate_equals(server_url.scheme, "https", f"Validate that the {KUBELET_CONF_PATH} server URL of {host_name} uses https")
        validate_list_contains(IPAddressKeywords.normalize_ip_address(server_url.hostname), expected_addresses, f"Validate that the {KUBELET_CONF_PATH} server URL of {host_name} uses the cluster-host floating address")


@mark.p1
@mark.lab_has_standby_controller
def test_haproxy_and_kube_apiserver_have_no_bind_conflict():
    """
    Test case to validate that HAProxy and the kube-apiserver instances coexist without competing for a port

    HAProxy owns the load balancer port on the cluster-host floating address, while each kube-apiserver
    binds its own controller unit address on a different port. Both can therefore be listening at the same
    time, which is what makes the active/active control plane possible. A regression that made either one
    bind the address of the other would show up as a bind conflict and take the API down.

    Preconditions:
        - Healthy AIO-DX system with HAProxy and both kube-apiservers running

    Setup:
        - Establish an SSH connection to the active controller
        - Collect the cluster-host floating and unit addresses

    Test Steps:
        1. Verify HAProxy owns the load balancer port on the active controller
        2. Verify each kube-apiserver is pinned to its own cluster-host unit address
        3. Verify each kube-apiserver listens on its direct port without duplicated bindings
        4. Verify HAProxy and both kube-apiserver pods are running

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    cluster_host_addresses = EtcdAddressKeywords(ssh_connection).get_cluster_host_addresses()
    floating_addresses = cluster_host_addresses.get_floating_addresses()
    active_controller_name = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    get_logger().log_info(f"The active controller of this lab is {active_controller_name}")

    # HAProxy follows the floating address, so it is only expected to be listening on the active controller.
    get_logger().log_test_case_step(f"Validating that HAProxy owns port {HAPROXY_LOAD_BALANCER_PORT} on {active_controller_name}")
    active_controller_sockets = SsKeywords(ssh_connection).get_listening_sockets(active_controller_name)
    load_balancer_sockets = list(filter(lambda listening_socket: listening_socket.get_port() == HAPROXY_LOAD_BALANCER_PORT, active_controller_sockets))
    validate_greater_than(len(load_balancer_sockets), 0, f"Validate that a socket is listening on port {HAPROXY_LOAD_BALANCER_PORT} on {active_controller_name}")

    # The platform binds the load balancer port on several addresses, one per platform network,
    # so the cluster-host floating address is expected to be among them rather than the only one.
    floating_load_balancer_sockets = list(filter(lambda listening_socket: listening_socket.get_address() in floating_addresses, load_balancer_sockets))
    bound_addresses = [listening_socket.get_address() for listening_socket in load_balancer_sockets]
    validate_greater_than(
        len(floating_load_balancer_sockets),
        0,
        f"Validate that {active_controller_name} listens on port {HAPROXY_LOAD_BALANCER_PORT} on a cluster-host floating address {floating_addresses}, bound addresses are {bound_addresses}",
    )
    for listening_socket in floating_load_balancer_sockets:
        socket_address = listening_socket.get_address()
        process_name = listening_socket.get_process_name()
        validate_equals(process_name, HAPROXY_SERVICE_NAME, f"Validate that the port {HAPROXY_LOAD_BALANCER_PORT} listener of {active_controller_name} on {socket_address} is owned by HAProxy")

    controllers = SystemHostListKeywords(ssh_connection).get_system_host_list().get_controllers()
    for controller in controllers:
        host_name = controller.get_host_name()
        unit_addresses = cluster_host_addresses.get_unit_addresses(host_name)
        get_logger().log_test_case_step(f"Validating the kube-apiserver bind address of {host_name}")

        controller_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        apiserver_keywords = KubeApiserverKeywords(controller_ssh)
        bind_address = apiserver_keywords.get_bind_address(host_name)
        advertise_address = apiserver_keywords.get_advertise_address(host_name)

        # A manifest with neither flag is reported on its own, because it means the kube-apiserver binds
        # every interface rather than the unit address the test case expects, which is a different
        # finding from binding one specific but incorrect address.
        pinned_address = bind_address if bind_address is not None else advertise_address
        validate_not_none(pinned_address, f"Validate that the kube-apiserver manifest of {host_name} declares a --bind-address or an --advertise-address instead of binding every interface")
        # Pinning the unit address of the controller also rules out the floating address owned by HAProxy.
        validate_list_contains(pinned_address, unit_addresses, f"Validate that the kube-apiserver of {host_name} is pinned to its own cluster-host unit address")

        get_logger().log_test_case_step(f"Validating the port bindings of {host_name}")
        controller_sockets = SsKeywords(controller_ssh).get_listening_sockets(host_name)
        direct_port_addresses = [listening_socket.get_address() for listening_socket in controller_sockets if listening_socket.get_port() == KUBE_APISERVER_DIRECT_PORT]
        validate_greater_than(len(direct_port_addresses), 0, f"Validate that the kube-apiserver of {host_name} listens on port {KUBE_APISERVER_DIRECT_PORT}, listening addresses are {direct_port_addresses}")
        if bind_address is not None:
            validate_list_contains(bind_address, direct_port_addresses, f"Validate that the kube-apiserver of {host_name} listens on port {KUBE_APISERVER_DIRECT_PORT} on its --bind-address")
        else:
            # A build that only sets --advertise-address leaves the socket on a wildcard address, which also
            # accepts connections on the advertised address. A wildcard listener is therefore only accepted
            # in this case, and never when the manifest has an explicit --bind-address.
            accepted_addresses = [advertise_address, *WILDCARD_LISTEN_ADDRESSES]
            matching_addresses = [address for address in direct_port_addresses if address in accepted_addresses]
            validate_greater_than(
                len(matching_addresses),
                0,
                f"Validate that the kube-apiserver of {host_name} listens on port {KUBE_APISERVER_DIRECT_PORT} on its --advertise-address or a wildcard address {accepted_addresses}, listening addresses are {direct_port_addresses}",
            )

        # A bind conflict would either prevent one of the services from starting or show up as the
        # same address and port pair being claimed twice, so the pairs are expected to be unique.
        endpoints = [(listening_socket.get_address(), listening_socket.get_port()) for listening_socket in controller_sockets]
        duplicated_endpoints = [endpoint for endpoint in set(endpoints) if endpoints.count(endpoint) > 1]
        validate_equals(duplicated_endpoints, [], f"Validate that no address and port pair is claimed more than once on {host_name}")

    get_logger().log_test_case_step(f"Validating that HAProxy and the kube-apiserver instances are both running on {active_controller_name}")

    # HAProxy is owned by the service manager rather than by systemd, so 'systemctl is-active haproxy'
    # reports it as inactive even while it is running and serving the load balancer port.
    haproxy_is_enabled = SMKeywords(ssh_connection).is_service_enabled(HAPROXY_SERVICE_NAME)
    validate_equals(haproxy_is_enabled, True, f"Validate that the service manager reports {HAPROXY_SERVICE_NAME} as enabled-active on {active_controller_name}")
    apiserver_pods = KubectlGetPodsKeywords(ssh_connection).get_pods(namespace="kube-system", label=KUBE_APISERVER_POD_LABEL).get_pods()
    validate_equals(len(apiserver_pods), len(controllers), f"Validate that one kube-apiserver pod is running per controller, found {[pod.get_name() for pod in apiserver_pods]}")
    for pod in apiserver_pods:
        validate_equals(pod.get_status(), "Running", f"Validate that the kube-apiserver pod {pod.get_name()} is Running")


@mark.p2
@mark.lab_has_standby_controller
def test_kubeadm_config_includes_all_etcd_endpoints() -> None:
    """
    Test case to validate that the kubeadm configuration includes all 3 etcd endpoints for HA

    On a system with two controllers and a 3-member etcd cluster, the kubeadm ClusterConfiguration must list
    all 3 etcd endpoints (floating IP + controller-0 unit IP + controller-1 unit IP) so that the
    kube-apiserver can fail over to the remaining members if one becomes unavailable. The failover
    itself is covered by test_kube_api_survives_loss_of_one_etcd_process.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Collect the expected cluster-host floating and unit addresses

    Test Steps:
        1. Read etcd.external.endpoints from the kubeadm-config ConfigMap
        2. Verify the endpoint addresses match the cluster-host addresses of the system
        3. Verify the kube-apiserver manifest on the active controller lists all 3 etcd endpoints

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    active_controller_name = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()

    # Collect the expected addresses: floating + controller-0 unit + controller-1 unit
    address_keywords = EtcdAddressKeywords(ssh_connection)
    cluster_host_addresses = address_keywords.get_cluster_host_addresses()
    floating_addresses = cluster_host_addresses.get_floating_addresses()
    unit_addresses = dict(cluster_host_addresses.get_unit_addresses_by_host())
    expected_addresses = set(extract_addresses_from_etcd_endpoints(address_keywords.get_all_etcd_endpoints()))

    get_logger().log_info(f"Expected etcd endpoint addresses (floating + unit): {expected_addresses}")

    get_logger().log_test_case_step("Inspecting kubeadm-config ConfigMap for etcd.external.endpoints")
    kubeadm_endpoints = get_etcd_endpoints_from_kubeadm_config(ssh_connection)
    validate_equals(
        len(kubeadm_endpoints),
        ETCD_EXPECTED_MEMBER_COUNT,
        f"Validate that kubeadm-config lists exactly {ETCD_EXPECTED_MEMBER_COUNT} etcd endpoints, found {len(kubeadm_endpoints)}: {kubeadm_endpoints}",
    )

    get_logger().log_test_case_step("Verifying etcd endpoint addresses match expected cluster-host addresses")
    kubeadm_addresses = extract_addresses_from_etcd_endpoints(kubeadm_endpoints)
    get_logger().log_info(f"Addresses extracted from kubeadm etcd endpoints: {kubeadm_addresses}")

    # Verify each endpoint address is one of the expected cluster-host addresses
    for address in kubeadm_addresses:
        validate_list_contains(
            address,
            list(expected_addresses),
            f"Validate that etcd endpoint address {address} is among the expected cluster-host addresses {expected_addresses}",
        )

    # Verify that at least the floating address and both unit addresses are covered
    has_floating = any(addr in floating_addresses for addr in kubeadm_addresses)
    validate_equals(
        has_floating,
        True,
        f"Validate that at least one etcd endpoint uses the floating address {floating_addresses}, found addresses: {kubeadm_addresses}",
    )
    for controller_name, controller_addrs in unit_addresses.items():
        has_unit = any(addr in controller_addrs for addr in kubeadm_addresses)
        validate_equals(
            has_unit,
            True,
            f"Validate that at least one etcd endpoint uses the {controller_name} unit address {controller_addrs}, found addresses: {kubeadm_addresses}",
        )

    get_logger().log_test_case_step(f"Verifying kube-apiserver manifest on {active_controller_name} has all 3 etcd endpoints")
    manifest_endpoints = KubeApiserverKeywords(ssh_connection).get_etcd_servers(active_controller_name)
    validate_equals(
        len(manifest_endpoints),
        ETCD_EXPECTED_MEMBER_COUNT,
        f"Validate that kube-apiserver --etcd-servers lists exactly {ETCD_EXPECTED_MEMBER_COUNT} endpoints, found {len(manifest_endpoints)}: {manifest_endpoints}",
    )

    # Verify the manifest endpoints match the kubeadm-config endpoints
    manifest_addresses = extract_addresses_from_etcd_endpoints(manifest_endpoints)
    kubeadm_addresses_set = set(extract_addresses_from_etcd_endpoints(kubeadm_endpoints))
    manifest_addresses_set = set(manifest_addresses)
    validate_equals(
        manifest_addresses_set,
        kubeadm_addresses_set,
        f"Validate that kube-apiserver --etcd-servers addresses {manifest_addresses_set} match kubeadm-config addresses {kubeadm_addresses_set}",
    )


@mark.p2
@mark.lab_has_standby_controller
def test_kube_api_survives_loss_of_one_etcd_process(request: FixtureRequest) -> None:
    """
    Test case to validate that the Kubernetes API keeps working when one etcd process is killed

    The kube-apiserver is configured with every etcd member, so killing the etcd process of one
    member must not interrupt the API, and systemd must restart the killed member on its own.

    Only the fixed member of the standby controller is killed. The active controller also runs the
    floating member, so killing every etcd process there would take 2 of the 3 members down at once,
    lose quorum and make the service manager fail over.

    This test case is destructive. It kills an etcd process and it only runs when the etcd cluster
    is fully healthy beforehand, because killing a member of an already degraded cluster would drop
    it below quorum.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify the Kubernetes API is functional
        2. Kill the fixed etcd member of the standby controller with SIGKILL
        3. Verify the Kubernetes API remains functional
        4. Verify systemd restarts the killed member with a new process id
        5. Verify all etcd members are healthy again

    Teardown:
        - Wait for every etcd member to be healthy again
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(ssh_connection).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(ssh_connection, endpoints).validate_preconditions()
    standby_name = SystemHostListKeywords(ssh_connection).get_standby_controller().get_host_name()
    etcd_keywords = EtcdKeywords(ssh_connection, endpoints=endpoints)
    fixed_index = etcd_keywords.get_member_list().get_fixed_member_index_for_host(standby_name, EtcdAddressKeywords(ssh_connection).get_cluster_host_addresses())
    fixed_member_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(standby_name))

    def _wait_for_etcd_healthy() -> None:
        get_logger().log_teardown_step("Wait for every etcd member to be healthy again")
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=API_RECOVERY_TIMEOUT)

    request.addfinalizer(_wait_for_etcd_healthy)

    get_logger().log_test_case_step("Confirming the Kubernetes API is functional")
    api_ok_before = KubeApiHealthKeywords(ssh_connection).is_api_functional()
    validate_equals(api_ok_before, True, "Validate that the API is functional before killing an etcd process")

    get_logger().log_test_case_step(f"Killing fixed-{fixed_index} on {standby_name}")
    pid_before_kill = fixed_member_keywords.get_fixed_member_pid()
    validate_not_equals(pid_before_kill, "0", f"Validate that fixed-{fixed_index} is running on {standby_name} before it is killed")
    fixed_member_keywords.kill_fixed_member()

    get_logger().log_test_case_step("Verifying the Kubernetes API remains functional")
    api_ok_after = KubeApiHealthKeywords(ssh_connection).wait_for_api_functional(timeout=60)
    validate_equals(api_ok_after, True, f"Validate that the API remains functional after killing fixed-{fixed_index} on {standby_name}")

    # systemd restarts etcd-fixed.service after the kill, so a running process with a different id
    # proves the member was really killed and came back on its own.
    get_logger().log_test_case_step(f"Waiting for systemd to restart fixed-{fixed_index}")
    validate_equals_with_retry(
        lambda: fixed_member_keywords.get_fixed_member_pid() not in ("0", pid_before_kill),
        True,
        f"Validate that fixed-{fixed_index} on {standby_name} was restarted with a new process id after the kill",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=5,
    )

    get_logger().log_test_case_step("Verifying all etcd members are healthy again")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=API_RECOVERY_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_system_recovers_on_uncontrolled_loss_of_active_controller(request: FixtureRequest):
    """
    Test case to validate that the system recovers on its own when the active controller is lost

    The active controller is force rebooted to stand in for a power failure or a crash. The
    standby controller must take over, the etcd cluster must keep quorum with its two remaining
    members, the Kubernetes API must stay available through the surviving controller, and no
    committed write may be lost. Once the rebooted controller comes back, the 3 member cluster
    must re-form without any manual step.

    This test case is destructive. It force reboots a controller and it only runs when the etcd
    cluster is fully healthy beforehand, because taking a member down from an already degraded
    cluster would drop it below quorum.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Validate destructive-test preconditions before any reboot

    Test Steps:
        1. Writing the test key into etcd
        2. Force rebooting the active controller
        3. Waiting for the standby controller to become the active controller
        4. Validating that etcd keeps quorum while one controller is down
        5. Validating that the Kubernetes API answers through the surviving controller
        6. Reading the test key back to confirm that no committed data was lost
        7. Waiting for the rebooted controller to come back up
        8. Validating that the 3 member etcd cluster re-forms

    Teardown:
        - Delete the test key written into etcd
        - Swact back to the initial active controller, which rejoined as the standby controller
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(ssh_connection).get_all_etcd_endpoints()

    # The precondition is checked before anything is rebooted, so an already degraded cluster
    # stops the test instead of being pushed below quorum by it.
    EtcdDestructiveTestKeywords(ssh_connection, endpoints).validate_preconditions()
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    original_active_name = host_list_keywords.get_active_controller().get_host_name()
    original_standby_name = host_list_keywords.get_standby_controller().get_host_name()
    get_logger().log_info(f"The active controller is {original_active_name} and the standby controller is {original_standby_name}")
    test_key = "/failover/active-loss"
    test_value = f"active-loss-{int(time.time())}"

    # The rebooted controller rejoins as the standby, so the lab is returned to the controller that was
    # active when the test started. The key is deleted by its own finalizer.
    request.addfinalizer(lambda: cleanup_swact_back_to_initial_controller(original_active_name))

    get_logger().log_test_case_step(f"Writing {test_key} into etcd")
    EtcdKeywords(ssh_connection, endpoints=endpoints).put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))

    get_logger().log_test_case_step(f"Force rebooting the active controller {original_active_name}")
    previous_uptime = force_reboot_controller(original_active_name)

    # Every command from here on has to go through the surviving controller, because the one that
    # was rebooted is down and the floating address has moved.
    surviving_ssh = LabConnectionKeywords().get_ssh_for_hostname(original_standby_name)
    etcd_keywords = EtcdKeywords(surviving_ssh, endpoints=endpoints)

    get_logger().log_test_case_step(f"Waiting for {original_standby_name} to become the active controller")
    # get_active_controller_name_or_none returns None while the service manager is mid-failover, so
    # validate_equals_with_retry keeps polling until the surviving controller reports itself active.
    validate_equals_with_retry(
        lambda: get_active_controller_name_or_none(surviving_ssh),
        original_standby_name,
        f"Validate that {original_standby_name} took over as the active controller",
        timeout=SWACT_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step("Validating that etcd keeps quorum while one controller is down")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_QUORUM_MEMBER_COUNT, timeout=API_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step(f"Validating that the Kubernetes API answers through {original_standby_name}")
    api_available = KubeApiHealthKeywords(surviving_ssh).wait_for_api_functional(timeout=API_RECOVERY_TIMEOUT)
    validate_equals(api_available, True, f"Validate that the Kubernetes API answers through {original_standby_name} while {original_active_name} is down")

    get_logger().log_test_case_step(f"Reading {test_key} back to confirm that no committed data was lost")
    observed_value = etcd_keywords.get(test_key)
    validate_equals(observed_value, test_value, f"Validate that {test_key} still holds the value that was committed before the failover")

    get_logger().log_test_case_step(f"Waiting for {original_active_name} to come back up")
    host_recovered = SystemHostRebootKeywords(surviving_ssh).wait_for_force_reboot(original_active_name, previous_uptime, reboot_timeout=CONTROLLER_REBOOT_TIMEOUT)
    validate_equals(host_recovered, True, f"Validate that {original_active_name} came back online, unlocked, enabled and available")

    get_logger().log_test_case_step("Validating that the 3 member etcd cluster re-forms")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=CONTROLLER_REBOOT_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_system_unaffected_by_loss_of_standby_controller(request: FixtureRequest):
    """
    Test case to validate that losing the standby controller does not disturb the running system

    The standby controller is force rebooted to stand in for a power failure or a crash. Unlike
    the loss of the active controller, this must be a non event: the etcd cluster keeps quorum
    with its two remaining members, the Kubernetes API keeps serving both reads and writes, and
    the service manager must not swact, because the controller that was lost was not the one
    running the services.

    This test case is destructive. It force reboots a controller and it only runs when the etcd
    cluster is fully healthy beforehand, because taking a member down from an already degraded
    cluster would drop it below quorum.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Validate destructive-test preconditions and record baseline alarms
        - Read the sandbox image of the active controller, which the workload runs

    Test Steps:
        1. Identify the active and the standby controllers
        2. Write a test key into etcd
        3. Force reboot the standby controller
        4. Wait for the standby controller to go down
        5. Verify etcd keeps quorum while the standby controller is down
        6. Verify the Kubernetes API still serves reads and writes
        7. Verify the same controller is still active
        8. Wait for the standby controller to come back up
        9. Verify the 3 member etcd cluster is fully healthy again and no new alarm is raised

    Teardown:
        - Delete the test deployment created during the test
        - Delete the test key written into etcd
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(ssh_connection).get_all_etcd_endpoints()

    # The precondition is checked before anything is rebooted, so an already degraded cluster
    # stops the test instead of being pushed below quorum by it.
    EtcdDestructiveTestKeywords(ssh_connection, endpoints).validate_preconditions()
    test_deployment_name = f"standby-loss-workload-{int(time.time())}"

    # The alarms already raised before the test starts are recorded, so that the check at the end
    # asks for no new alarm rather than for a completely alarm free system, which would fail on a
    # lab that was already carrying an unrelated alarm.
    baseline_alarms = {(alarm.get_alarm_id(), alarm.get_entity_id()) for alarm in AlarmListKeywords(ssh_connection).alarm_list()}
    get_logger().log_info(f"The alarms already raised before the test starts are {sorted(baseline_alarms)}")

    get_logger().log_test_case_step("Identifying the active and the standby controllers")
    host_list_keywords = SystemHostListKeywords(ssh_connection)
    original_active_name = host_list_keywords.get_active_controller().get_host_name()
    standby_name = host_list_keywords.get_standby_controller().get_host_name()
    get_logger().log_info(f"The active controller is {original_active_name} and the standby controller is {standby_name}")
    test_key = "/failover/standby-loss"
    test_value = f"standby-loss-{int(time.time())}"

    # The workload runs the sandbox image, which containerd keeps on every host that runs pods, so the pod starts
    # without pulling an image and the test does not need a registry. The deployment finalizer is registered before
    # the deployment is created, so a failure at any step still leaves the lab as it was found.
    workload_image = ContainerdConfigKeywords(ssh_connection).get_sandbox_image()
    request.addfinalizer(lambda: cleanup_deployment_by_name(test_deployment_name))

    get_logger().log_test_case_step(f"Writing {test_key} into etcd")
    EtcdKeywords(ssh_connection, endpoints=endpoints).put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))

    get_logger().log_test_case_step(f"Force rebooting the standby controller {standby_name}")
    previous_uptime = force_reboot_controller(standby_name)

    # The active controller is untouched by this test, so it stays the point of control throughout.
    active_ssh = LabConnectionKeywords().get_ssh_for_hostname(original_active_name)

    # The forced reboot starts a few seconds after force_reboot_controller returns, so the test waits until the
    # fixed etcd member of the standby controller stops answering. The checks below then run while the standby
    # is really down.
    get_logger().log_test_case_step(f"Waiting for {standby_name} to go down")
    validate_equals_with_retry(
        lambda: EtcdKeywords(active_ssh, endpoints=endpoints).get_healthy_endpoint_count(),
        ETCD_QUORUM_MEMBER_COUNT,
        f"Validate that the etcd member of {standby_name} stopped answering, which shows that {standby_name} is down",
        timeout=SWACT_TIMEOUT,
        polling_sleep_time=5,
    )

    get_logger().log_test_case_step("Validating that etcd keeps quorum while the standby controller is down")
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    etcd_keywords.wait_for_healthy_endpoints(ETCD_QUORUM_MEMBER_COUNT, timeout=API_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Validating that the Kubernetes API still serves reads")
    api_available = KubeApiHealthKeywords(active_ssh).is_api_functional()
    validate_equals(api_available, True, f"Validate that the Kubernetes API still answers reads while {standby_name} is down")

    # A write proves more than a read, because a read can be served from a cache while the
    # cluster is degraded, whereas a write has to reach etcd and be committed.
    get_logger().log_test_case_step(f"Validating that the Kubernetes API still serves writes by creating the deployment {test_deployment_name}")
    KubectlCreateDeploymentsKeywords(active_ssh).create_deployment(test_deployment_name, workload_image)
    deployments = KubectlGetDeploymentsKeywords(active_ssh).get_deployments().get_deployments()
    deployment_names = [deployment.get_name() for deployment in deployments]
    validate_list_contains(test_deployment_name, deployment_names, f"Validate that the deployment {test_deployment_name} was created while {standby_name} is down")

    get_logger().log_test_case_step(f"Validating that {original_active_name} is still the active controller")
    validate_equals_with_retry(
        lambda: get_active_controller_name_or_none(active_ssh),
        original_active_name,
        f"Validate that {original_active_name} is still the active controller, so that losing {standby_name} did not cause a swact",
        timeout=SWACT_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step(f"Waiting for {standby_name} to come back up")
    host_recovered = SystemHostRebootKeywords(active_ssh).wait_for_force_reboot(standby_name, previous_uptime, reboot_timeout=CONTROLLER_REBOOT_TIMEOUT)
    validate_equals(host_recovered, True, f"Validate that {standby_name} came back online, unlocked, enabled and available")

    get_logger().log_test_case_step("Validating that the 3 member etcd cluster recovers fully")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=CONTROLLER_REBOOT_TIMEOUT)
    observed_value = etcd_keywords.get(test_key)
    validate_equals(observed_value, test_value, f"Validate that {test_key} still holds the value that was committed before the standby was lost")

    # The test case asks for a fully recovered system with no new alarms. Only the alarms that were
    # not already there before the test are looked at, so an unrelated alarm carried by the lab
    # beforehand is not reported as damage caused by this test case. Transient alarms raised by the
    # reboot itself (for example a brief configuration-out-of-date on the recovering controller) are
    # given time to clear, so the check polls until no new alarm remains rather than snapshotting once.
    def _new_alarms() -> list:
        final_alarms = {(alarm.get_alarm_id(), alarm.get_entity_id()) for alarm in AlarmListKeywords(active_ssh).alarm_list()}
        return sorted(final_alarms - baseline_alarms)

    # Poll until no new alarm remains, giving transient reboot alarms time to clear, instead
    # of a hand-rolled sleep loop.
    validate_equals_with_retry(
        _new_alarms,
        [],
        f"Validate that losing {standby_name} left no new alarm behind, the alarms before the test were {sorted(baseline_alarms)}",
        timeout=API_RECOVERY_TIMEOUT,
        polling_sleep_time=15,
    )


@mark.p2
@mark.lab_has_standby_controller
@mark.lab_is_aio
def test_workloads_unaffected_during_active_controller_loss(request: FixtureRequest) -> None:
    """
    Verifies that running workloads survive the uncontrolled loss of the active controller.

    The workload replicas are spread across both controllers, so the pods on the surviving controller
    must keep running untouched while the active controller is lost, and every replica must be Running
    again once the lost controller has recovered.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster
        - Both controllers unlocked, enabled and available

    Setup:
        - Establish an SSH connection to the active controller
        - Validate destructive-test preconditions
        - Read the sandbox image of both controllers, which the workload runs

    Test Steps:
        1. Deploy a test workload with pods spread across both controllers
        2. Record the nodes the test pods are scheduled on
        3. Force reboot the active controller
        4. Reconnect through the floating address and verify the standby controller is now active
        5. Verify the test workload keeps running on the surviving controller
        6. Wait for the rebooted controller to recover
        7. Verify all workloads are healthy after the recovery

    Teardown:
        - Delete the test deployment
        - Swact back to the initial active controller if it is no longer active
    """
    test_deployment_name = "ha-workload-test"
    # The pods of a deployment are named '<deployment>-<replica set hash>-<suffix>', so matching this prefix does not pick up
    # an unrelated pod whose name only contains the deployment name.
    test_pod_name_prefix = f"{test_deployment_name}-"
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()
    host_list_keywords = SystemHostListKeywords(active_ssh)
    active_name = host_list_keywords.get_active_controller().get_host_name()
    standby_name = host_list_keywords.get_standby_controller().get_host_name()

    # The workload runs the sandbox image, which containerd keeps on every host that runs pods, so the pods start
    # without pulling an image and the test does not need a registry. The replicas are spread across both
    # controllers, so both have to use the same sandbox image.
    workload_image = ContainerdConfigKeywords(active_ssh).get_sandbox_image()
    standby_sandbox_image = ContainerdConfigKeywords(LabConnectionKeywords().get_ssh_for_hostname(standby_name)).get_sandbox_image()
    validate_equals(standby_sandbox_image, workload_image, f"Validate that {standby_name} uses the same sandbox image as {active_name}, so the workload starts on both controllers without pulling an image")

    # The lab is returned to its initial active controller and the deployment is removed, each by its own finalizer,
    # so a failure in one cleanup does not skip the other.
    request.addfinalizer(lambda: cleanup_swact_back_to_initial_controller(active_name))
    request.addfinalizer(lambda: cleanup_deployment_by_name(test_deployment_name))

    get_logger().log_test_case_step(f"Deploying the test workload spread across both controllers ({workload_image}, {WORKLOAD_TEST_REPLICAS} replicas)")
    # The deployment is created without replicas and the spread constraint is set together with the replica count,
    # so the scheduler places every replica with the constraint in effect and each controller runs at least one.
    KubectlCreateDeploymentsKeywords(active_ssh).create_deployment(test_deployment_name, workload_image, replicas=0)
    KubectlPatchDeploymentsKeywords(active_ssh).spread_replicas_across_hosts(test_deployment_name, WORKLOAD_TEST_REPLICAS)
    KubectlGetPodsKeywords(active_ssh).wait_for_pods_to_reach_status("Running", pod_names=[test_deployment_name], timeout=API_RECOVERY_TIMEOUT)
    KubectlGetDeploymentsKeywords(active_ssh).validate_deployment_exists(test_deployment_name)

    get_logger().log_test_case_step("Recording which nodes the test pods are scheduled on")
    pods = KubectlGetPodsKeywords(active_ssh).get_pods().get_pods()
    test_pods = [pod for pod in pods if pod.get_name().startswith(test_pod_name_prefix)]
    get_logger().log_info(f"Test pods and their nodes: {[(pod.get_name(), pod.get_node()) for pod in test_pods]}")
    validate_equals(len(test_pods), WORKLOAD_TEST_REPLICAS, f"Validate that all {WORKLOAD_TEST_REPLICAS} test workload pods are scheduled")
    # The pods on the standby controller are the ones expected to keep running untouched when the active controller is lost.
    survivor_pod_names = sorted(pod.get_name() for pod in test_pods if pod.get_node() == standby_name)
    validate_greater_than(len(survivor_pod_names), 0, f"Validate that the spread constraint placed at least one test pod on the standby controller {standby_name}, pods are on {[pod.get_node() for pod in test_pods]}")

    get_logger().log_test_case_step(f"Force rebooting the active controller {active_name}")
    previous_uptime = force_reboot_controller(active_name)

    get_logger().log_test_case_step(f"Reconnecting through the floating address and validating that {standby_name} is now the active controller")
    # The connection is opened while the reboot of the active controller is still pending and is then used across the
    # failover. SSHConnection clears its cached host keys on every connect, so the key that the floating address
    # presents after the failover is accepted when the connection is reopened.
    standby_ssh = LabConnectionKeywords().get_active_controller_ssh()
    validate_equals_with_retry(
        lambda: get_active_controller_name_or_none(standby_ssh),
        standby_name,
        f"Validate that {standby_name} is now the active controller after failover",
        timeout=SWACT_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step(f"Checking that the test workload keeps running on the surviving controller {standby_name}")
    validate_equals_with_retry(
        lambda: KubeApiHealthKeywords(standby_ssh).is_api_functional(),
        True,
        f"Validate that the Kubernetes API is reachable through the surviving controller {standby_name}",
        timeout=API_RECOVERY_TIMEOUT,
        polling_sleep_time=5,
    )

    # Pods on the controller that was lost keep showing Running until Kubernetes marks that node NotReady and
    # evicts them, so only the pods on the surviving controller show that the workload is still served.
    def _running_test_pods_on_survivor() -> list[str]:
        survivor_pods = KubectlGetPodsKeywords(standby_ssh).get_pods().get_pods()
        return sorted(pod.get_name() for pod in survivor_pods if pod.get_name().startswith(test_pod_name_prefix) and pod.get_node() == standby_name and pod.get_status() == "Running")

    # The same pods, with the same names, must still be Running, which shows they were not disturbed by the failover.
    validate_equals_with_retry(
        lambda: [pod_name for pod_name in survivor_pod_names if pod_name in _running_test_pods_on_survivor()],
        survivor_pod_names,
        f"Validate that the test pods on {standby_name} kept running through the failover",
        timeout=API_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step(f"Waiting for {active_name} to recover")
    host_recovered = SystemHostRebootKeywords(standby_ssh).wait_for_force_reboot(active_name, previous_uptime, reboot_timeout=CONTROLLER_REBOOT_TIMEOUT)
    validate_equals(host_recovered, True, f"Validate that {active_name} came back online after force reboot")

    get_logger().log_test_case_step("Verifying all workloads healthy post-recovery")
    KubectlGetPodsKeywords(standby_ssh).wait_for_pods_to_reach_status("Running", pod_names=[test_deployment_name], timeout=CONTROLLER_REBOOT_TIMEOUT)
    pods = KubectlGetPodsKeywords(standby_ssh).get_pods().get_pods()
    test_pods = [pod for pod in pods if pod.get_name().startswith(test_pod_name_prefix)]
    running_pods = [pod for pod in test_pods if pod.get_status() == "Running"]
    validate_equals(len(running_pods), WORKLOAD_TEST_REPLICAS, f"Validate that all {WORKLOAD_TEST_REPLICAS} replicas are Running after recovery")


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_quorum_lost_when_two_members_down(request: FixtureRequest) -> None:
    """
    Verifies that etcd quorum is correctly lost when two out of three members are stopped, and that
    quorum is restored once a second member is brought back online.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the etcd endpoints for the system
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify all 3 etcd members are healthy
        2. Stop fixed-0 and verify quorum is held with 2 of 3 members
        3. Stop fixed-1 and verify no etcd endpoint reports healthy, because the cluster lost its quorum
        4. Verify a write fails without quorum
        5. Start fixed-0 and verify quorum is restored with 2 of 3 members
        6. Start fixed-1 and verify the full 3 member cluster is healthy

    Teardown:
        - Ensure both fixed etcd members are started and remove the test key
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    # Each fixed member is stopped and started through a connection to the controller that hosts it. Both controllers
    # are read from the member list before anything is stopped, because the list cannot be read once quorum is lost.
    member_list = etcd_keywords.get_member_list()
    cluster_host_addresses = EtcdAddressKeywords(active_ssh).get_cluster_host_addresses()
    fixed_0_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(member_list.get_fixed_member_host_name(0, cluster_host_addresses)))
    fixed_1_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(member_list.get_fixed_member_host_name(1, cluster_host_addresses)))
    test_key = "/ha-test/quorum-two-down"
    test_value = "quorum-validation"

    # Both fixed members are started again even when the test fails partway through, so a mid
    # test failure does not leave the cluster below quorum on the lab. The key is deleted after the
    # members are started again, because etcd only accepts the delete with quorum, and only when it
    # was written. One finalizer does both, so that the order is fixed.
    written_keys = []

    def _restore_members_and_cleanup_key() -> None:
        get_logger().log_teardown_step("Ensure both fixed etcd members are started")
        fixed_0_keywords.start_fixed_member()
        fixed_1_keywords.start_fixed_member()
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_FULL_QUORUM_RECOVERY_TIMEOUT)
        for key in written_keys:
            cleanup_etcd_key(endpoints, key)

    request.addfinalizer(_restore_members_and_cleanup_key)

    get_logger().log_test_case_step("Confirming 3 healthy etcd members")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Stopping fixed-0; verifying quorum held (2/3)")
    fixed_0_keywords.stop_fixed_member()
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        ETCD_QUORUM_MEMBER_COUNT,
        "Validate that quorum is held after stopping fixed-0 (2 healthy members)",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )

    # put fails on a non zero return code, so a write that etcd did not commit stops the test here.
    etcd_keywords.put(test_key, test_value)
    written_keys.append(test_key)

    get_logger().log_test_case_step("Stopping fixed-1; verifying quorum lost")
    fixed_1_keywords.stop_fixed_member()
    # The health check of an endpoint commits a proposal through the raft log, so once quorum is lost no endpoint
    # reports healthy, including the member that is still running. The failed write below shows that the lost quorum
    # is the reason.
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        0,
        "Validate that no etcd endpoint is healthy after stopping fixed-1, because the cluster lost its quorum",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )

    get_logger().log_test_case_step("Attempting write which should fail without quorum")
    etcd_keywords.put_expecting_quorum_loss(test_key, "should-fail")

    get_logger().log_test_case_step("Restarting fixed-0; verifying quorum restored (2/3)")
    fixed_0_keywords.start_fixed_member()
    etcd_keywords.wait_for_healthy_endpoints(ETCD_QUORUM_MEMBER_COUNT, timeout=ETCD_FULL_QUORUM_RECOVERY_TIMEOUT)
    etcd_keywords.put(test_key, test_value)

    get_logger().log_test_case_step("Restarting fixed-1; verifying full cluster (3/3)")
    fixed_1_keywords.start_fixed_member()
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_FULL_QUORUM_RECOVERY_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_api_available_during_single_backend_outage(request: FixtureRequest) -> None:
    """
    Verifies that the API keeps working through HAProxy while one kube-apiserver backend is down, and after that backend is restored.

    The kube-apiserver of the standby controller is stopped by moving its static pod manifest out of the
    manifests directory. Whether HAProxy spreads requests over both backends again is covered by
    test_both_kube_apiservers_actively_serving_requests.

    Preconditions:
        - Healthy system with two controllers and HAProxy load balancing both kube-apiservers

    Setup:
        - Establish an SSH connection to the active and standby controllers
        - Validate that both controllers are unlocked, enabled and available

    Test Steps:
        1. Verify both kube-apiserver backends are listening
        2. Stop kube-apiserver on the standby controller
        3. Wait for the standby kube-apiserver to stop listening
        4. Verify the API keeps working through the remaining backend
        5. Restore kube-apiserver on the standby controller
        6. Wait for the standby kube-apiserver to listen again
        7. Verify the API works through HAProxy after the backend recovered

    Teardown:
        - Restore the kube-apiserver manifest on the standby controller
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    SystemHostControllerHealthKeywords(active_ssh).validate_controllers_healthy()
    host_list_keywords = SystemHostListKeywords(active_ssh)
    active_name = host_list_keywords.get_active_controller().get_host_name()
    standby_name = host_list_keywords.get_standby_controller().get_host_name()
    standby_ssh = LabConnectionKeywords().get_standby_controller_ssh()

    get_logger().log_test_case_step("Confirming both kube-apiserver backends are listening")
    active_apiserver_listening = KubeApiserverKeywords(active_ssh).is_listening(active_name)
    standby_apiserver_listening = KubeApiserverKeywords(standby_ssh).is_listening(standby_name)
    validate_equals(active_apiserver_listening, True, f"Validate that kube-apiserver is listening on {active_name}")
    validate_equals(standby_apiserver_listening, True, f"Validate that kube-apiserver is listening on {standby_name}")

    # The standby kube-apiserver manifest is restored even if a validation below fails, so a failed run does not
    # leave the standby backend disabled. restore_manifest does nothing once the manifest is back in place.
    def _restore_manifest() -> None:
        get_logger().log_teardown_step(f"Restore kube-apiserver manifest on {standby_name}")
        KubeApiserverKeywords(standby_ssh).restore_manifest()

    request.addfinalizer(_restore_manifest)

    get_logger().log_test_case_step(f"Stopping kube-apiserver on standby controller {standby_name}")
    KubeApiserverKeywords(standby_ssh).disable_manifest()

    get_logger().log_test_case_step(f"Waiting for kube-apiserver on {standby_name} to stop listening")
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).is_listening(standby_name),
        False,
        f"Validate that kube-apiserver is no longer listening on {standby_name}",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    # HAProxy can keep routing requests to the stopped backend until its health check marks it down, so the
    # call is retried until the timeout instead of being made once.
    get_logger().log_test_case_step("Verifying the API keeps working through the remaining backend")
    validate_equals_with_retry(
        lambda: KubeApiHealthKeywords(active_ssh).is_api_functional(),
        True,
        f"Validate that the API works through HAProxy while the {standby_name} backend is down",
        timeout=HAPROXY_FAILOVER_TIMEOUT,
        polling_sleep_time=2,
    )

    get_logger().log_test_case_step(f"Restoring kube-apiserver on standby controller {standby_name}")
    KubeApiserverKeywords(standby_ssh).restore_manifest()

    get_logger().log_test_case_step(f"Waiting for kube-apiserver on {standby_name} to listen again")
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).is_listening(standby_name),
        True,
        f"Validate that kube-apiserver is listening again on {standby_name}",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step("Verifying the API works through HAProxy after the backend recovered")
    api_functional = KubeApiHealthKeywords(active_ssh).wait_for_api_functional(timeout=API_RECOVERY_TIMEOUT)
    validate_equals(api_functional, True, "Validate that the API works through HAProxy after the standby backend recovered")
    active_apiserver_listening = KubeApiserverKeywords(active_ssh).is_listening(active_name)
    validate_equals(active_apiserver_listening, True, f"Validate that kube-apiserver is still listening on {active_name}")


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_mtls_enforcement(request: FixtureRequest):
    """
    Verifies that etcd enforces mutual TLS authentication on all endpoints, rejecting plain HTTP
    connections, HTTPS without client certificates, and connections with invalid client certificates.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the etcd endpoints and resolve the per-member addresses

    Test Steps:
        1. Verify each etcd endpoint accepts HTTPS with the correct mTLS certificates, which also shows that it is reachable
        2. Verify each etcd endpoint does not serve a plain HTTP connection
        3. Verify each etcd endpoint rejects HTTPS without a client certificate
        4. Verify each etcd endpoint rejects HTTPS with an untrusted client certificate
        5. Verify etcdctl with the proper credentials can write and read a key

    Teardown:
        - Remove the temporary fake client certificate files
        - Delete the test key written into etcd
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    endpoint_addresses = extract_addresses_from_etcd_endpoints(endpoints)
    mtls_probe_keywords = EtcdMtlsProbeKeywords(active_ssh)
    fake_client_key = "/tmp/fake-etcd.key"
    fake_client_cert = "/tmp/fake-etcd.crt"
    test_key = "/ha-test/mtls"
    test_value = "mtls-validation"

    def _remove_fake_certs() -> None:
        get_logger().log_teardown_step("Remove temporary fake client certificate files")
        mtls_probe_keywords.remove_files([fake_client_key, fake_client_cert])

    request.addfinalizer(_remove_fake_certs)

    # One untrusted client certificate is enough for every endpoint.
    mtls_probe_keywords.generate_self_signed_client_cert(fake_client_key, fake_client_cert)
    for address in endpoint_addresses:
        endpoint_url = f"[{address}]:{ETCD_CLIENT_PORT}" if ":" in address else f"{address}:{ETCD_CLIENT_PORT}"

        get_logger().log_test_case_step(f"Attempting HTTPS with correct mTLS certs to {endpoint_url}")
        # The etcd client key (/etc/etcd/etcd-client.key) is readable only by root, so the successful
        # mTLS request must run with sudo. Without sudo, curl cannot read the key and reports http_code
        # 000, which would make a correctly enforced, working mTLS endpoint look like a failure.
        # This runs first, because it shows that the endpoint is reachable, which the rejections below rely on.
        result = mtls_probe_keywords.probe_health_endpoint(
            f"https://{endpoint_url}",
            ca_cert_path=ETCD_CA_CERT_PATH,
            client_cert_path=ETCD_CLIENT_CERT_PATH,
            client_key_path=ETCD_CLIENT_KEY_PATH,
            use_sudo=True,
        )
        validate_equals(result.get_http_code(), "200", f"Validate that correct mTLS connection to {endpoint_url} succeeds with HTTP 200, the probe returned {result}")

        get_logger().log_test_case_step(f"Attempting plain HTTP connection to {endpoint_url}")
        # etcd only speaks TLS on its client port, so the connection is closed without an HTTP status code. The
        # curl exit status is checked, so an endpoint that is not reachable cannot pass as a refusal.
        result = mtls_probe_keywords.probe_health_endpoint(f"http://{endpoint_url}")
        validate_equals(result.is_plain_http_refused(), True, f"Validate that plain HTTP connection to {endpoint_url} is refused, the probe returned {result}")

        get_logger().log_test_case_step(f"Attempting HTTPS without client cert to {endpoint_url}")
        result = mtls_probe_keywords.probe_health_endpoint(f"https://{endpoint_url}", ca_cert_path=ETCD_CA_CERT_PATH)
        validate_equals(result.is_rejected_by_server(), True, f"Validate that HTTPS without client cert to {endpoint_url} is rejected by the server, the probe returned {result}")

        get_logger().log_test_case_step(f"Attempting HTTPS with wrong client cert to {endpoint_url}")
        result = mtls_probe_keywords.probe_health_endpoint(
            f"https://{endpoint_url}",
            ca_cert_path=ETCD_CA_CERT_PATH,
            client_cert_path=fake_client_cert,
            client_key_path=fake_client_key,
        )
        validate_equals(result.is_rejected_by_server(), True, f"Validate that wrong client cert to {endpoint_url} is rejected by the server, the probe returned {result}")

    get_logger().log_test_case_step("Verifying etcdctl with proper credentials succeeds")
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    etcd_keywords.put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))
    observed_value = etcd_keywords.get(test_key)
    validate_equals(observed_value, test_value, "Validate that etcdctl with proper mTLS credentials can read the value back")


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_data_consistency_across_all_members(request: FixtureRequest) -> None:
    """
    Verifies that data written to one etcd member is immediately readable from the other two members.

    The 3-member cluster has a floating member, which runs on the active controller and is reached through the
    cluster-host floating address, and one fixed member on each controller, each reached through the unit address of
    its controller. Every read and write goes to one of these three members, and linearizable reads confirm that a
    write through one member is visible through the other two.

    Preconditions:
        - Healthy system with two controllers and a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the endpoints of the floating member and of the fixed member of each controller

    Test Steps:
        1. Write through the floating member and read from the fixed members
        2. Write through the fixed member of controller-0 and read from the floating member and the fixed member of controller-1
        3. Verify all members are healthy after the cross-member writes

    Teardown:
        - Delete the consistency test keys from etcd
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()

    # get_all_etcd_endpoints lists the floating member first, then the fixed member of controller-0 and of controller-1.
    # On a dual-stack lab it still lists each member once, so the endpoints are picked by role from that fixed order.
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    floating_endpoint, fixed_0_endpoint, fixed_1_endpoint = endpoints
    fixed_endpoints = {"controller-0": fixed_0_endpoint, "controller-1": fixed_1_endpoint}
    test_key_1 = "/ha-test/consistency-floating"
    test_value_1 = f"floating-write-{int(time.time())}"
    test_key_2 = "/ha-test/consistency-fixed0"
    test_value_2 = f"fixed0-write-{int(time.time())}"

    get_logger().log_test_case_step("Writing via the floating member, reading from the fixed members")
    EtcdKeywords(active_ssh, endpoints=[floating_endpoint]).put(test_key_1, test_value_1)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key_1))
    # etcdctl get is a linearizable read by default, so the member only answers once it has applied every
    # committed write. A single read therefore proves the value is immediately visible, and a retry would
    # hide exactly the replication lag this test is meant to catch.
    for controller_name, fixed_endpoint in fixed_endpoints.items():
        observed_value = EtcdKeywords(active_ssh, endpoints=[fixed_endpoint]).get(test_key_1)
        validate_equals(observed_value, test_value_1, f"Validate that the fixed member of {controller_name} returns the value written via the floating member")

    get_logger().log_test_case_step("Writing via the fixed member of controller-0, reading from the floating member and the fixed member of controller-1")
    EtcdKeywords(active_ssh, endpoints=[fixed_0_endpoint]).put(test_key_2, test_value_2)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key_2))
    observed_value = EtcdKeywords(active_ssh, endpoints=[floating_endpoint]).get(test_key_2)
    validate_equals(observed_value, test_value_2, "Validate that the floating member returns the value written via the fixed member of controller-0")
    observed_value = EtcdKeywords(active_ssh, endpoints=[fixed_1_endpoint]).get(test_key_2)
    validate_equals(observed_value, test_value_2, "Validate that the fixed member of controller-1 returns the value written via the fixed member of controller-0")

    get_logger().log_test_case_step("Verifying all members are healthy after the cross-member writes")
    EtcdKeywords(active_ssh, endpoints=endpoints).wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)


@mark.p2
@mark.lab_has_standby_controller
def test_etcd_quorum_maintained_one_member_down(request: FixtureRequest) -> None:
    """
    Verifies that etcd quorum is maintained when one member is stopped, that writes still succeed
    with 2 out of 3 members, the Kubernetes API is unaffected, and the stopped member rejoins
    as a healthy voter after restart.

    Preconditions:
        - Healthy AIO-DX system with a 3-member etcd cluster

    Setup:
        - Establish an SSH connection to the active controller
        - Build the etcd endpoints for the system
        - Validate destructive-test preconditions

    Test Steps:
        1. Verify all 3 etcd members are healthy
        2. Stop fixed-1
        3. Verify the cluster stays operational with 2 healthy members
        4. Write a new key while one member is down
        5. Verify the Kubernetes API is unaffected
        6. Start fixed-1 again
        7. Verify fixed-1 rejoined as a voting member and holds the key written while it was down

    Teardown:
        - Ensure the stopped fixed member is started and remove the test key
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    address_keywords = EtcdAddressKeywords(active_ssh)
    endpoints = address_keywords.get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()
    etcd_keywords = EtcdKeywords(active_ssh, endpoints=endpoints)
    # Each fixed member runs on its own controller, so the keywords act through a connection to the controller that
    # hosts fixed-1. That controller is read from the member list while the cluster is healthy.
    fixed_1_host_name = etcd_keywords.get_member_list().get_fixed_member_host_name(1, address_keywords.get_cluster_host_addresses())
    fixed_member_keywords = EtcdFixedMemberKeywords(LabConnectionKeywords().get_ssh_for_hostname(fixed_1_host_name))
    test_key = "/ha-test/quorum-one-down"
    test_value = f"quorum-one-down-{int(time.time())}"

    # fixed-1 is started again even when the test fails partway through, so a mid test failure
    # does not leave the cluster with a stopped member on the lab.
    def _restore_member() -> None:
        get_logger().log_teardown_step("Ensure fixed-1 etcd member is started")
        fixed_member_keywords.start_fixed_member()
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_restore_member)

    get_logger().log_test_case_step("Confirming 3 etcd members are healthy")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Stopping fixed-1")
    fixed_member_keywords.stop_fixed_member()

    get_logger().log_test_case_step("Verifying cluster operational with 2 healthy members")
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        ETCD_QUORUM_MEMBER_COUNT,
        f"Validate that {ETCD_QUORUM_MEMBER_COUNT} members are healthy after stopping fixed-1",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )

    get_logger().log_test_case_step("Writing a new key with one member down")
    # put fails on a non zero return code, so a write that etcd did not commit stops the test here. The key is
    # deleted by a finalizer that runs while the cluster still holds quorum.
    etcd_keywords.put(test_key, test_value)
    request.addfinalizer(lambda: cleanup_etcd_key(endpoints, test_key))

    get_logger().log_test_case_step("Verifying Kubernetes API is unaffected")
    api_functional = KubeApiHealthKeywords(active_ssh).is_api_functional()
    validate_equals(api_functional, True, "Validate that Kubernetes API is functional with one etcd member down")

    get_logger().log_test_case_step("Restarting fixed-1")
    fixed_member_keywords.start_fixed_member()

    get_logger().log_test_case_step("Verifying member rejoins as healthy voter")
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)
    voting_member_count = etcd_keywords.get_member_list().get_voting_member_count()
    validate_equals(voting_member_count, ETCD_EXPECTED_MEMBER_COUNT, f"Validate that all {ETCD_EXPECTED_MEMBER_COUNT} etcd members are voting members after the restart")

    # The client url of fixed-1 is built from the unit address of the controller that hosts it. A linearizable read
    # served by that member only returns once the member has applied the write, which proves it caught up with the key
    # that was written while it was down.
    fixed_1_unit_addresses = address_keywords.get_cluster_host_addresses().get_unit_addresses(fixed_1_host_name)
    fixed_1_endpoints = EtcdKeywords.build_endpoints(fixed_1_unit_addresses[:1])
    rejoined_member_value = EtcdKeywords(active_ssh, endpoints=fixed_1_endpoints).get(test_key)
    validate_equals(rejoined_member_value, test_value, f"Validate that fixed-1 on {fixed_1_host_name} at {fixed_1_endpoints} holds {test_key} that was written while it was down")


@mark.p2
@mark.lab_has_standby_controller
def test_fixed_etcd_local_storage_floating_on_drbd() -> None:
    """
    Verifies the storage architecture: fixed etcd members use local storage (/opt/etcd-fixed/)
    that is NOT on DRBD, while the floating etcd member uses DRBD-replicated storage (/opt/etcd/).

    Preconditions:
        - Healthy AIO-DX system with fixed and floating etcd members

    Setup:
        - Establish an SSH connection to the active and standby controllers

    Test Steps:
        1. Verify the fixed etcd data directory exists on both controllers
        2. Verify the fixed etcd data directory is not on a DRBD device on either controller
        3. Verify the floating etcd data directory is on a DRBD device on the active controller
        4. Verify the drbd-etcd resource is connected and UpToDate

    Teardown:
        - None
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    host_list_keywords = SystemHostListKeywords(active_ssh)
    active_name = host_list_keywords.get_active_controller().get_host_name()
    standby_name = host_list_keywords.get_standby_controller().get_host_name()
    standby_ssh = LabConnectionKeywords().get_standby_controller_ssh()
    controller_connections = {active_name: active_ssh, standby_name: standby_ssh}

    get_logger().log_test_case_step(f"Checking {ETCD_FIXED_DATA_DIR} exists on {active_name} and {standby_name}")
    for host_name, host_ssh in controller_connections.items():
        validate_equals(FileKeywords(host_ssh).path_exists(ETCD_FIXED_DATA_DIR), True, f"Validate that {ETCD_FIXED_DATA_DIR} exists on {host_name}")

    get_logger().log_test_case_step(f"Verifying {ETCD_FIXED_DATA_DIR} is NOT on DRBD on {active_name} and {standby_name}")
    for host_name, host_ssh in controller_connections.items():
        validate_equals(DrbdKeywords(host_ssh).is_path_on_drbd(ETCD_FIXED_DATA_DIR), False, f"Validate that {ETCD_FIXED_DATA_DIR} is NOT mounted on a DRBD device on {host_name}")

    get_logger().log_test_case_step(f"Verifying {ETCD_FLOATING_DATA_DIR} IS on DRBD on {active_name}")
    validate_equals(DrbdKeywords(active_ssh).is_path_on_drbd(ETCD_FLOATING_DATA_DIR), True, f"Validate that {ETCD_FLOATING_DATA_DIR} IS mounted on a DRBD device on {active_name}")

    get_logger().log_test_case_step("Verifying drbdadm status shows connected/synced")
    drbd_keywords = DrbdKeywords(active_ssh)
    validate_equals(drbd_keywords.is_resource_connected(ETCD_DRBD_RESOURCE_NAME), True, f"Validate that DRBD {ETCD_DRBD_RESOURCE_NAME} shows a connected/healthy connection state")
    validate_equals(drbd_keywords.is_resource_synced(ETCD_DRBD_RESOURCE_NAME), True, f"Validate that DRBD {ETCD_DRBD_RESOURCE_NAME} shows UpToDate (synced) state")


@mark.p2
@mark.lab_has_standby_controller
def test_haproxy_failover_single_apiserver_down(request: FixtureRequest):
    """
    Verifies that the API keeps working through HAProxy when a single kube-apiserver is killed, and that the
    killed apiserver is automatically restarted by kubelet.

    kubelet restarts the killed apiserver within seconds, so the test cannot tell whether a request was served
    by the surviving backend or by the restarted one, and it does not read the backend state that HAProxy itself
    reports. It shows that the old process was replaced, that the API answers after the kill, and that both
    kube-apiserver pods are Running again.

    Preconditions:
        - Healthy AIO-DX system with HAProxy load balancing both kube-apiservers

    Setup:
        - Establish an SSH connection to the active and standby controllers
        - Validate destructive-test preconditions

    Test Steps:
        1. Confirming both kube-apiserver pods are Running
        2. Killing kube-apiserver on the standby controller
        3. Verifying kubectl still succeeds via HAProxy
        4. Waiting for kube-apiserver to restart on standby
        5. Verifying both kube-apiserver pods are Running again

    Teardown:
        - Wait for the standby kube-apiserver to be running again
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    standby_name = SystemHostListKeywords(active_ssh).get_standby_controller().get_host_name()
    standby_ssh = LabConnectionKeywords().get_standby_controller_ssh()
    endpoints = EtcdAddressKeywords(active_ssh).get_all_etcd_endpoints()
    EtcdDestructiveTestKeywords(active_ssh, endpoints).validate_preconditions()

    get_logger().log_test_case_step("Confirming both kube-apiserver pods are Running")
    controller_count = len(SystemHostListKeywords(active_ssh).get_controllers())
    running_pods = KubectlGetPodsKeywords(active_ssh).get_running_pods(namespace="kube-system", label=KUBE_APISERVER_POD_LABEL)
    validate_equals(len(running_pods), controller_count, "Validate that one kube-apiserver pod is Running per controller")

    # kubelet restarts the killed static pod on its own, so the teardown waits for the standby
    # kube-apiserver to be running again rather than restarting it. This leaves the lab healthy
    # even when an assertion below failed before the restart was confirmed.
    def _wait_for_apiserver_running() -> None:
        get_logger().log_teardown_step("Wait for the standby kube-apiserver to be running again")
        validate_equals_with_retry(
            lambda: KubeApiserverKeywords(standby_ssh).is_process_running(),
            True,
            f"Validate that kube-apiserver is running again on {standby_name} after the test",
            timeout=ETCD_RECOVERY_TIMEOUT,
            polling_sleep_time=10,
        )

    request.addfinalizer(_wait_for_apiserver_running)

    get_logger().log_test_case_step(f"Killing kube-apiserver on {standby_name}")
    pid_before_kill = KubeApiserverKeywords(standby_ssh).get_process_pid()
    validate_not_equals(pid_before_kill, "", f"Validate that kube-apiserver is running on {standby_name} before it is killed")
    KubeApiserverKeywords(standby_ssh).kill_process()
    # The process id changes both when the process is gone and when kubelet has already started a new one, so this
    # shows that the killed process was replaced, not that the apiserver was down for any length of time.
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).get_process_pid() != pid_before_kill,
        True,
        f"Validate that kube-apiserver on {standby_name} no longer runs with the killed process id {pid_before_kill}",
        timeout=HAPROXY_FAILOVER_TIMEOUT,
        polling_sleep_time=2,
    )

    get_logger().log_test_case_step("Verifying kubectl still succeeds via HAProxy")
    api_functional = KubeApiHealthKeywords(active_ssh).is_api_functional()
    validate_equals(api_functional, True, "Validate that kubectl commands succeed via HAProxy while standby apiserver is down")

    get_logger().log_test_case_step("Waiting for kube-apiserver to restart on standby")
    validate_equals_with_retry(
        lambda: KubeApiserverKeywords(standby_ssh).is_process_running(),
        True,
        f"Validate that kube-apiserver restarted on {standby_name}",
        timeout=ETCD_RECOVERY_TIMEOUT,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step("Verifying both kube-apiserver pods are Running again")
    apiserver_pod_names = [p.get_name() for p in KubectlGetPodsKeywords(active_ssh).get_pods(namespace="kube-system", label=KUBE_APISERVER_POD_LABEL).get_pods()]
    KubectlGetPodsKeywords(active_ssh).wait_for_pods_to_reach_status("Running", pod_names=apiserver_pod_names, namespace="kube-system", timeout=ETCD_RECOVERY_TIMEOUT)
    running_pods = KubectlGetPodsKeywords(active_ssh).get_running_pods(namespace="kube-system", label=KUBE_APISERVER_POD_LABEL)
    validate_equals(len(running_pods), controller_count, f"Validate that one kube-apiserver pod is Running per controller after recovery, found {[pod.get_name() for pod in running_pods]}")


@mark.p2
@mark.lab_has_standby_controller
def test_both_kube_apiservers_actively_serving_requests() -> None:
    """
    Verifies that both kube-apiserver instances are actively serving API requests by checking that
    each apiserver's request counter grows when traffic is generated, confirming HAProxy
    distributes load across both backends.

    The test only uses the kube-apiserver and HAProxy of the two controllers, so it is valid on any
    system with two controllers, whether AIO-DX or standard, with or without workers.

    Preconditions:
        - Healthy system with two controllers and HAProxy load balancing both kube-apiservers

    Setup:
        - Establish an SSH connection to the active and standby controllers

    Test Steps:
        1. Verify 2 kube-apiserver pods are Running
        2. Record the apiserver request counts on both controllers
        3. Generate 100 API requests
        4. Read the apiserver request counts again on both controllers
        5. Verify both apiservers served requests

    Teardown:
        - None
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    host_list = SystemHostListKeywords(active_ssh)
    active_name = host_list.get_active_controller().get_host_name()
    standby_name = host_list.get_standby_controller().get_host_name()
    standby_ssh = LabConnectionKeywords().get_standby_controller_ssh()

    get_logger().log_test_case_step("Verifying 2 kube-apiserver pods are Running")
    running_pods = KubectlGetPodsKeywords(active_ssh).get_running_pods(namespace="kube-system", label=KUBE_APISERVER_POD_LABEL)
    validate_equals(len(running_pods), 2, f"Validate that 2 kube-apiserver pods are Running, found {[pod.get_name() for pod in running_pods]}")

    # Each kube-apiserver exposes an 'apiserver_request_total' counter on its /metrics endpoint,
    # which is a direct, audit-policy-independent signal of how many requests that apiserver has served.
    # admin.conf points at the HAProxy load balancer address, so a read through it can be served by
    # either apiserver. Each controller's counter is therefore read from its own apiserver on the
    # direct port over the loopback address, which bypasses HAProxy.
    active_metrics = KubectlGetRawMetricsKeywords(active_ssh, ADMIN_CONF_PATH)
    standby_metrics = KubectlGetRawMetricsKeywords(standby_ssh, ADMIN_CONF_PATH)
    local_apiserver_url = f"https://127.0.0.1:{KUBE_APISERVER_DIRECT_PORT}"
    # The platform keeps both apiservers busy with hundreds of requests a minute, so the whole counter grows on
    # both of them whatever HAProxy does with the test requests. Only the series of the generated requests, a
    # namespaced LIST of pods, is counted, because nothing else on the system sends that request.
    generated_request_labels = {"verb": "LIST", "resource": "pods", "scope": "namespace", "subresource": ""}

    def _active_count() -> float:
        return active_metrics.get_apiserver_request_total(local_apiserver_url, generated_request_labels)

    def _standby_count() -> float:
        return standby_metrics.get_apiserver_request_total(local_apiserver_url, generated_request_labels)

    get_logger().log_test_case_step("Recording apiserver request counts on both controllers")
    active_count_before = _active_count()
    standby_count_before = _standby_count()
    get_logger().log_info(f"apiserver_request_total before: {active_name}={active_count_before}, {standby_name}={standby_count_before}")

    get_logger().log_test_case_step(f"Generating {API_REQUEST_COUNT} API requests")
    # The requests only generate load. Any failure is raised by the keyword and fails the test, so a
    # flaky API is not hidden behind a tolerance.
    get_pods_keywords = KubectlGetPodsKeywords(active_ssh)
    for _ in range(API_REQUEST_COUNT):
        get_pods_keywords.get_pods(namespace="kube-system")

    # The counter is updated as each apiserver serves requests, so poll until the two counters have grown by at
    # least the number of generated requests rather than sleeping for a fixed interval. A request counter only takes
    # whole values, so a growth greater than one less than the request count is a growth of at least the request
    # count. The observed growth is logged on each attempt, so a failure shows the real numbers.
    get_logger().log_test_case_step("Re-checking apiserver request counts on both controllers")
    validate_greater_than_with_retry(
        lambda: (_active_count() - active_count_before) + (_standby_count() - standby_count_before),
        API_REQUEST_COUNT - 1,
        f"Validate that the apiservers counted at least the {API_REQUEST_COUNT} generated requests",
        timeout=30,
        polling_sleep_time=2,
    )
    active_growth = _active_count() - active_count_before
    standby_growth = _standby_count() - standby_count_before
    get_logger().log_info(f"apiserver request growth: {active_name}={active_growth}, {standby_name}={standby_growth}")

    get_logger().log_test_case_step("Verifying both apiservers served requests")
    validate_greater_than(active_growth, 0, f"Validate that the apiserver on {active_name} served some of the generated requests")
    validate_greater_than(standby_growth, 0, f"Validate that the apiserver on {standby_name} served some of the generated requests")
