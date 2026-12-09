"""Verify controller-2 addresses and the host names known by every controller."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.addrpool.system_addrpool_list_keywords import SystemAddrpoolListKeywords
from keywords.cloud_platform.system.host.system_host_addr_keywords import SystemHostAddrKeywords
from keywords.linux.hosts.hosts_file_keywords import HostsFileKeywords
from keywords.linux.ip.ip_keywords import IPKeywords


@mark.p1
@mark.lab_is_multiplex
def test_multiplex_controller_addresses() -> None:
    """Verify controller-2 addresses and the host names known by every controller.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check controller-2 has management, cluster-host and pxeboot addresses
        2. Check controller-2 has no OAM address
        3. Check every controller resolves each controller to the same unique address

    Teardown:
        - None
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    addresses = [item.get_address() for item in SystemHostAddrKeywords(ssh_connection).get_system_host_addr_list("controller-2").get_system_host_addr()]
    address_pools = SystemAddrpoolListKeywords(ssh_connection).get_system_addrpool_list()

    get_logger().log_test_case_step("Check controller-2 has management, cluster-host and pxeboot addresses")
    for pool_name in ["management", "cluster-host"]:
        has_address = any(address_pools.is_address_in_pool(pool_name, address) for address in addresses)
        validate_equals(has_address, True, f"controller-2 has an address in the {pool_name} pool")
    # The host address list does not report pxeboot addresses, so read the ones configured on the host
    interfaces = IPKeywords(lab_connection_keywords.get_ssh_pass("controller-2")).get_ip_br_addr().get_ip_br_addr_objects()
    configured_addresses = [ip_object.get_ip_address() for interface in interfaces for ip_object in interface.get_ip_objects()]
    has_pxeboot_address = any(address_pools.is_address_in_pool("pxeboot", address) for address in configured_addresses)
    validate_equals(has_pxeboot_address, True, "controller-2 has an address in the pxeboot pool")

    get_logger().log_test_case_step("Check controller-2 has no OAM address")
    has_oam_address = any(address_pools.is_address_in_pool("oam", address) for address in addresses)
    validate_equals(has_oam_address, False, "controller-2 has no OAM address")

    get_logger().log_test_case_step("Check every controller resolves each controller to the same unique address")
    host_names = [f"controller-{index}{suffix}" for index in range(3) for suffix in ["", "-cluster-host"]]
    hosts_file = HostsFileKeywords(ssh_connection).get_hosts_file()
    expected_addresses = [hosts_file.get_address_for_name(name) for name in host_names]
    validate_equals(len(set(expected_addresses)), len(host_names), "Every controller name has a unique address")
    controller_connections = {
        "controller-0": lab_connection_keywords.get_ssh_for_hostname("controller-0"),
        "controller-1": lab_connection_keywords.get_ssh_for_hostname("controller-1"),
        "controller-2": lab_connection_keywords.get_ssh_pass("controller-2"),
    }
    for controller_name, controller_connection in controller_connections.items():
        controller_hosts_file = HostsFileKeywords(controller_connection).get_hosts_file()
        observed_addresses = [controller_hosts_file.get_address_for_name(name) for name in host_names]
        validate_equals(observed_addresses, expected_addresses, f"{controller_name} resolves all controller names")
