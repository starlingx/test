"""Object for one row of 'system interface-network-list'."""


class SystemInterfaceNetworkObject:
    """One network assigned to a host interface."""

    def __init__(self, uuid: str, hostname: str, interface_name: str, network_name: str) -> None:
        """Constructor.

        Args:
            uuid (str): UUID of the assignment.
            hostname (str): Host name.
            interface_name (str): Interface name.
            network_name (str): Network name.
        """
        self.uuid = uuid
        self.hostname = hostname
        self.interface_name = interface_name
        self.network_name = network_name

    def get_uuid(self) -> str:
        """Getter for the assignment UUID.

        Returns:
            str: UUID of the assignment.
        """
        return self.uuid

    def get_hostname(self) -> str:
        """Getter for the host name.

        Returns:
            str: Host name.
        """
        return self.hostname

    def get_interface_name(self) -> str:
        """Getter for the interface name.

        Returns:
            str: Interface name.
        """
        return self.interface_name

    def get_network_name(self) -> str:
        """Getter for the network name.

        Returns:
            str: Network name.
        """
        return self.network_name

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Host, interface and network.
        """
        return f"{self.hostname} {self.interface_name} {self.network_name}"
