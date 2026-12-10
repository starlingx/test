"""Parser for 'system interface-network-list'."""

from typing import List

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.system.interface.objects.system_interface_network_object import SystemInterfaceNetworkObject
from keywords.cloud_platform.system.system_table_parser import SystemTableParser


class SystemInterfaceNetworkOutput:
    """Parsed output of 'system interface-network-list'."""

    def __init__(self, system_output: List[str]) -> None:
        """Constructor.

        Args:
            system_output (List[str]): Output of the command.
        """
        rows = SystemTableParser(system_output).get_output_values_list()
        self.interface_networks = [SystemInterfaceNetworkObject(row["uuid"], row["hostname"], row["ifname"], row["network_name"]) for row in rows]

    def get_interface_networks(self) -> List[SystemInterfaceNetworkObject]:
        """Getter for all assignments.

        Returns:
            List[SystemInterfaceNetworkObject]: All assignments.
        """
        return self.interface_networks

    def get_interface_names_without_network(self, network_name: str) -> List[str]:
        """Get the interfaces that have assignments but not the given network.

        Args:
            network_name (str): Network name.

        Returns:
            List[str]: Sorted interface names.
        """
        excluded = {item.get_interface_name() for item in self.interface_networks if item.get_network_name() == network_name}
        return sorted({item.get_interface_name() for item in self.interface_networks} - excluded)

    def get_network_names_on_interface(self, interface_name: str) -> List[str]:
        """Get the networks assigned to one interface.

        Args:
            interface_name (str): Interface name, for example 'lo'.

        Returns:
            List[str]: Network names assigned to that interface, in output order. Empty if none.
        """
        return [item.get_network_name() for item in self.interface_networks if item.get_interface_name() == interface_name]

    def has_network(self, network_name: str) -> bool:
        """Check whether a network is assigned to any interface.

        Args:
            network_name (str): Network name.

        Returns:
            bool: True if the network is assigned.
        """
        return any(item.get_network_name() == network_name for item in self.interface_networks)

    def get_interface_network(self, network_name: str) -> SystemInterfaceNetworkObject:
        """Get the assignment of a network.

        Args:
            network_name (str): Network name.

        Returns:
            SystemInterfaceNetworkObject: The first assignment of that network.

        Raises:
            KeywordException: If the network is not assigned.
        """
        for item in self.interface_networks:
            if item.get_network_name() == network_name:
                return item
        raise KeywordException(f"Network {network_name} is not assigned to any interface")
