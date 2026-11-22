CONTROLLER_0_NAME = "controller-0"
CONTROLLER_1_NAME = "controller-1"


class EtcdClusterHostAddressesObject:
    """
    Class to hold the cluster-host addresses that the etcd members listen on

    A dual stack lab has one cluster-host address pool per address family, so every kind of address
    is a list with one entry per pool.
    """

    def __init__(self, floating_addresses: list[str], controller_0_addresses: list[str], controller_1_addresses: list[str]):
        """
        Constructor

        Args:
            floating_addresses (list[str]): the normalized floating addresses, one per address pool
            controller_0_addresses (list[str]): the normalized controller-0 unit addresses, one per address pool
            controller_1_addresses (list[str]): the normalized controller-1 unit addresses, one per address pool
        """
        self.floating_addresses = floating_addresses
        self.unit_addresses = {CONTROLLER_0_NAME: controller_0_addresses, CONTROLLER_1_NAME: controller_1_addresses}

    def get_floating_addresses(self) -> list[str]:
        """
        Getter for the floating addresses

        Returns:
            list[str]: the floating addresses, one per address pool
        """
        return self.floating_addresses

    def get_unit_addresses(self, host_name: str) -> list[str]:
        """
        Getter for the unit addresses of one controller

        Args:
            host_name (str): the controller name, 'controller-0' or 'controller-1'

        Returns:
            list[str]: the unit addresses of the controller, one per address pool
        """
        return self.unit_addresses[host_name]

    def get_unit_addresses_by_host(self) -> list[tuple[str, list[str]]]:
        """
        Getter for the unit addresses of every controller

        Returns:
            list[tuple[str, list[str]]]: the controller name and its unit addresses, for each controller
        """
        return list(self.unit_addresses.items())

    def get_etcd_member_addresses(self) -> list[str]:
        """
        Getter for the address of each etcd member

        The 3 member cluster is made of one floating member, which follows the active controller, and
        one fixed member per controller. On a dual stack lab only the first address of each member is
        used, so that every member is listed once instead of once per address family.

        Returns:
            list[str]: the floating address, then the controller-0 and controller-1 unit addresses
        """
        return [self.floating_addresses[0], self.unit_addresses[CONTROLLER_0_NAME][0], self.unit_addresses[CONTROLLER_1_NAME][0]]
