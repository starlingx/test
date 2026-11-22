from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_greater_than
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.etcd.etcd_keywords import EtcdKeywords
from keywords.cloud_platform.etcd.objects.etcd_cluster_host_addresses_object import EtcdClusterHostAddressesObject
from keywords.cloud_platform.system.addrpool.system_addrpool_list_keywords import SystemAddrpoolListKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

CLUSTER_HOST_POOL_NAME = "cluster-host-subnet"


class EtcdAddressKeywords(BaseKeyword):
    """
    Class for keywords that find the addresses of the etcd members
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection to the active controller
        """
        self.ssh_connection = ssh_connection

    def get_cluster_host_addresses(self) -> EtcdClusterHostAddressesObject:
        """
        Gets the floating and unit addresses of every cluster-host address pool of the system

        The address pools are listed once and all the addresses are taken from that single list.

        Returns:
            EtcdClusterHostAddressesObject: the normalized cluster-host addresses
        """
        addrpools = SystemAddrpoolListKeywords(self.ssh_connection).get_system_addrpool_list().get_addrpool()
        cluster_host_pools = list(filter(lambda pool: CLUSTER_HOST_POOL_NAME in pool.get_name(), addrpools))
        validate_greater_than(len(cluster_host_pools), 0, f"Validate that at least one {CLUSTER_HOST_POOL_NAME} address pool is configured")

        addresses = EtcdClusterHostAddressesObject(
            floating_addresses=[IPAddressKeywords.normalize_ip_address(pool.get_floating_address()) for pool in cluster_host_pools],
            controller_0_addresses=[IPAddressKeywords.normalize_ip_address(pool.get_controller0_address()) for pool in cluster_host_pools],
            controller_1_addresses=[IPAddressKeywords.normalize_ip_address(pool.get_controller1_address()) for pool in cluster_host_pools],
        )
        get_logger().log_info(f"Cluster-host addresses configured on the system: floating={addresses.get_floating_addresses()}, units={addresses.get_unit_addresses_by_host()}")
        return addresses

    def get_all_etcd_endpoints(self) -> list[str]:
        """
        Builds the client urls of every expected etcd member of an AIO-DX system

        Returns:
            list[str]: the client url of every expected etcd member
        """
        endpoints = EtcdKeywords.build_endpoints(self.get_cluster_host_addresses().get_etcd_member_addresses())
        get_logger().log_info(f"The expected etcd endpoints of this system are {endpoints}")
        return endpoints
