"""Verify etcd runs one fixed member on every controller and no floating member."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.kubernetes.etcd_keywords import EtcdKeywords
from keywords.linux.hosts.hosts_file_keywords import HostsFileKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_etcd_fixed_members(request: FixtureRequest) -> None:
    """Verify etcd runs one fixed member on every controller and no floating member.

    Checks the member list, member addresses, health, the endpoints used by every
    kube-apiserver and that data written through one member is read from another.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check there is one voting fixed member per controller
        2. Check the member addresses are the controller cluster-host addresses
        3. Check every member endpoint is healthy
        4. Check every kube-apiserver uses all member endpoints
        5. Write a key through controller-0 and read it through controller-2

    Teardown:
        - Delete the test key

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    etcd_keywords = EtcdKeywords(ssh_connection)
    controller_0_endpoint = etcd_keywords.get_controller_endpoint("controller-0")
    controller_2_endpoint = etcd_keywords.get_controller_endpoint("controller-2")
    key_name = "multiplex-sanity-key"
    key_value = "multiplex-sanity-value"

    get_logger().log_test_case_step("Check there is one voting fixed member per controller")
    member_list = etcd_keywords.get_member_list(controller_0_endpoint)
    validate_equals(sorted(member.get_name() for member in member_list.get_members()), ["fixed-0", "fixed-1", "fixed-2"], "etcd has one fixed member per controller")
    validate_equals(len(member_list.get_learners()), 0, "No etcd member is a learner")

    get_logger().log_test_case_step("Check the member addresses are the controller cluster-host addresses")
    hosts_file = HostsFileKeywords(ssh_connection).get_hosts_file()
    cluster_host_addresses = sorted(hosts_file.get_address_for_name(f"controller-{unit}-cluster-host") for unit in range(3))
    validate_equals(member_list.get_client_addresses(), cluster_host_addresses, "etcd members use the controller cluster-host addresses")

    get_logger().log_test_case_step("Check every member endpoint is healthy")
    endpoint_health = etcd_keywords.get_endpoint_health(member_list.get_client_urls())
    validate_equals(endpoint_health.get_healthy_count(), 3, "All etcd endpoints are healthy")

    get_logger().log_test_case_step("Check every kube-apiserver uses all member endpoints")
    controller_connections = {
        "controller-0": lab_connection_keywords.get_ssh_for_hostname("controller-0"),
        "controller-1": lab_connection_keywords.get_ssh_for_hostname("controller-1"),
        "controller-2": lab_connection_keywords.get_ssh_pass("controller-2"),
    }
    for host_name, host_connection in controller_connections.items():
        apiserver_endpoints = EtcdKeywords(host_connection).get_kube_apiserver_etcd_endpoints()
        validate_equals(sorted(apiserver_endpoints), member_list.get_client_urls(), f"kube-apiserver on {host_name} uses all etcd members")

    get_logger().log_test_case_step("Write a key through controller-0 and read it through controller-2")

    def delete_test_key() -> None:
        get_logger().log_teardown_step("Delete the test key")
        etcd_keywords.delete_key(controller_0_endpoint, key_name)

    request.addfinalizer(delete_test_key)
    etcd_keywords.put_key(controller_0_endpoint, key_name, key_value)
    validate_equals(etcd_keywords.get_key_value(controller_2_endpoint, key_name), key_value, "The key is read through controller-2")
