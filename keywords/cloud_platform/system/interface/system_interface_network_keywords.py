from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.interface.objects.system_interface_network_output import SystemInterfaceNetworkOutput

class SystemInterfaceNetworkKeywords(BaseKeyword):
    """
    This class contains all the keywords related to the 'system addrpool' commands.
    """


    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): ssh for active controller.
        """
        self.ssh_connection = ssh_connection

    def interface_network_assign(self, hostname: str, interface_name: str, network_name: str) -> None:
        """
        Assign interface to network

        Args:
            hostname (str): The hostname
            interface_name (str): The interface name
            network_name (str): The network name
        """
        self.ssh_connection.send(
            source_openrc(f'system interface-network-assign {hostname} {interface_name} {network_name}'))
        self.validate_success_return_code(self.ssh_connection)

    def interface_network_assign_with_error(self, hostname: str, interface_name: str, network_name: str) -> str:
        """
        Run an interface to network assignment that is expected to be rejected.

        Args:
            hostname (str): The hostname
            interface_name (str): The interface name
            network_name (str): The network name

        Returns:
            str: The error message returned by the command.
        """
        output = self.ssh_connection.send(source_openrc(f"system interface-network-assign {hostname} {interface_name} {network_name}"))
        self.validate_cmd_rejection_return_code(self.ssh_connection)
        return "\n".join(output)

    def get_interface_network_list(self, hostname: str) -> SystemInterfaceNetworkOutput:
        """
        Get the networks assigned to the interfaces of a host.

        Args:
            hostname (str): The hostname

        Returns:
            SystemInterfaceNetworkOutput: Parsed 'system interface-network-list' output.
        """
        output = self.ssh_connection.send(source_openrc(f"system interface-network-list {hostname}"))
        self.validate_success_return_code(self.ssh_connection)
        return SystemInterfaceNetworkOutput(output)

    def interface_network_remove(self, interface_network_uuid: str) -> None:
        """
        Remove a network from an interface.

        Args:
            interface_network_uuid (str): UUID of the interface-network assignment.
        """
        self.ssh_connection.send(source_openrc(f"system interface-network-remove {interface_network_uuid}"))
        self.validate_success_return_code(self.ssh_connection)
