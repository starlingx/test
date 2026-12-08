import time

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_list_contains, validate_str_contains
from keywords.cloud_platform.etcd.etcd_address_keywords import EtcdAddressKeywords
from keywords.cloud_platform.etcd.etcd_destructive_test_keywords import EtcdDestructiveTestKeywords
from keywords.cloud_platform.etcd.etcd_fixed_member_keywords import EtcdFixedMemberKeywords
from keywords.cloud_platform.etcd.etcd_keywords import ETCD_EXPECTED_MEMBER_COUNT, EtcdKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.fault_management.alarms.objects.alarm_list_object import AlarmListObject
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.api_health.kube_api_health_keywords import KubeApiHealthKeywords
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

ETCD_RECOVERY_TIMEOUT = 120
ETCD_QUORUM_MEMBER_COUNT = 2
CONTROLLER_REBOOT_TIMEOUT = 1800
API_RECOVERY_TIMEOUT = 300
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
    fixed_member_keywords = EtcdFixedMemberKeywords(active_ssh, endpoints=endpoints)

    # Safety net: if the test fails before its explicit recovery step runs, make sure fixed-1 is
    # started again so the cluster is not left degraded on the lab.
    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure etcd member fixed-1 is started")
        fixed_member_keywords.start_fixed_member(1)
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_ensure_fixed_member_started)

    get_logger().log_test_case_step("Confirming the etcd cluster is healthy")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, "Validate that all etcd members are healthy")

    get_logger().log_test_case_step("Stopping etcd member fixed-1 to degrade the cluster")
    fixed_member_keywords.stop_fixed_member(1)

    get_logger().log_test_case_step("Confirming the etcd cluster reports exactly one member not healthy while the member is down")
    validate_equals_with_retry(
        etcd_keywords.get_healthy_endpoint_count,
        ETCD_EXPECTED_MEMBER_COUNT - 1,
        f"Validate that {ETCD_EXPECTED_MEMBER_COUNT - 1} etcd members are healthy when one member is degraded",
        timeout=ETCD_RECOVERY_TIMEOUT,
    )

    get_logger().log_test_case_step("Recovering etcd member fixed-1")
    fixed_member_keywords.start_fixed_member(1)
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    get_logger().log_test_case_step("Confirming the etcd cluster is healthy again after recovery")
    validate_equals(etcd_keywords.get_healthy_endpoint_count(), ETCD_EXPECTED_MEMBER_COUNT, "Validate that all etcd members are healthy again after recovery")


@mark.p2
@mark.lab_has_standby_controller
@mark.lab_is_aio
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
    fixed_member_keywords = EtcdFixedMemberKeywords(active_ssh, endpoints=endpoints)
    expected_alarm = AlarmListObject()
    expected_alarm.set_alarm_id(ALARM_850_003)

    # Safety net: if the test fails before its explicit recovery step runs, make sure fixed-1 is
    # started again so the cluster is not left degraded on the lab. Starting a member that is
    # already running is not an error, so this also runs after the explicit recovery step.
    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure etcd member fixed-1 is started and the cluster is healthy")
        fixed_member_keywords.start_fixed_member(1)
        etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)

    request.addfinalizer(_ensure_fixed_member_started)

    get_logger().log_test_case_step("Verifying 850.003 is defined in events configuration")
    events_config = FileKeywords(active_ssh).grep_file_with_sudo(ETCD_EVENTS_CONFIG_PATH, ALARM_850_003)
    validate_str_contains(events_config, ALARM_850_003, f"Validate that alarm {ALARM_850_003} is defined in {ETCD_EVENTS_CONFIG_PATH}")

    get_logger().log_test_case_step("Baseline: confirming no 850.003 alarm active")
    validate_equals(alarm_keywords.is_alarm_present(ALARM_850_003), False, "Validate that no 850.003 alarm is active at baseline")

    get_logger().log_test_case_step("Stopping etcd member fixed-1 and waiting for alarm 850.003 to be raised")
    fixed_member_keywords.stop_fixed_member(1)
    raised_alarms = alarm_keywords.wait_for_alarms_to_appear([expected_alarm])

    get_logger().log_test_case_step("Verifying alarm severity is major")
    validate_greater_than(len(raised_alarms), 0, "Validate that alarm 850.003 was raised before checking its severity")
    validate_equals(raised_alarms[0].get_severity().lower(), "major", "Validate that alarm 850.003 has major severity")

    get_logger().log_test_case_step("Recovering etcd member fixed-1")
    fixed_member_keywords.start_fixed_member(1)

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
    fixed_member_keywords = EtcdFixedMemberKeywords(ssh_connection, endpoints=endpoints)
    test_key = "/ha-test/three-member-cluster"
    test_value = f"three-member-{int(time.time())}"
    fault_key = "/ha-test/fault-tolerance"
    fault_value = f"fault-{int(time.time())}"

    def _ensure_fixed_member_started() -> None:
        get_logger().log_teardown_step("Ensure fixed-1 is started")
        fixed_member_keywords.start_fixed_member(1)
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
    fixed_member_keywords.stop_fixed_member(1)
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
    fixed_member_keywords.start_fixed_member(1)
    etcd_keywords.wait_for_healthy_endpoints(ETCD_EXPECTED_MEMBER_COUNT, timeout=ETCD_RECOVERY_TIMEOUT)
