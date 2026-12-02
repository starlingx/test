from contextlib import contextmanager
from typing import Generator, Optional

from config.configuration_manager import ConfigurationManager
from config.lab.objects.lab_config import LabConfig
from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from framework.ssh.ssh_connection_manager import SSHConnectionManager
from framework.ssh.ssh_tunnel import SSHTunnel
from framework.ssh.ssh_tunnel_info import SSHTunnelInfo
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords


class LabConnectionKeywords(BaseKeyword):
    """
    Class to hold Lab connection keywords
    """

    def __init__(self, lab_config: Optional[LabConfig] = None):
        """Constructor.

        By default every connection goes to the primary lab. Passing a lab config
        makes every method of this instance connect to that lab instead, such as a
        second system controller loaded from its own lab config file. All
        connection settings, including the jump host, then come from that lab
        config, because each lab config describes how to reach its own lab.

        Args:
            lab_config (Optional[LabConfig]): Lab config of the system to connect to.
                Defaults to None, which uses the primary lab config.
        """
        self.lab_config = lab_config

    def _get_lab_config(self) -> LabConfig:
        """Get the lab config this instance connects to.

        The primary lab config is read on every call rather than stored, so an
        instance created without a lab config keeps following the primary lab
        config, as before.

        Returns:
            LabConfig: The lab config given to the constructor, or the primary lab config.
        """
        if self.lab_config is not None:
            return self.lab_config
        return ConfigurationManager.get_lab_config()

    def get_active_controller_ssh(self) -> SSHConnection:
        """Gets the active controller ssh

        Returns:
            SSHConnection: the ssh for the active controller
        """
        lab_config = self._get_lab_config()

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            lab_config.get_floating_ip(),
            lab_config.get_admin_credentials().get_user_name(),
            lab_config.get_admin_credentials().get_password(),
            ssh_port=lab_config.get_ssh_port(),
            jump_host=jump_host_config,
        )

        return connection

    def get_standby_controller_ssh(self) -> SSHConnection:
        """
        Gets the standby controller ssh

        Returns:
            SSHConnection: the ssh for the standby controller
        """
        lab_config = self._get_lab_config()

        # get the standby controller
        standby_controller = SystemHostListKeywords(self.get_active_controller_ssh()).get_standby_controller()
        if not standby_controller:
            raise KeywordException("System does not have a standby controller")

        standby_host_name = standby_controller.get_host_name()

        standby_ip = lab_config.get_node(standby_host_name).get_ip()

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            standby_ip,
            lab_config.get_admin_credentials().get_user_name(),
            lab_config.get_admin_credentials().get_password(),
            name=standby_host_name,
            ssh_port=lab_config.get_ssh_port(standby_host_name),
            jump_host=jump_host_config,
        )

        return connection

    def get_ssh_for_hostname(self, hostname: str) -> SSHConnection:
        """
        Gets the ssh connection for the hostname

        Args:
             hostname (str): The name of the host

        Returns:
            SSHConnection: the ssh for the hostname

        """
        lab_config = self._get_lab_config()

        host_node = lab_config.get_node(hostname)
        if not host_node:
            raise KeywordException(f"System does not have '{hostname}'")

        host_type = host_node.get_type()
        if any(node_type in host_type for node_type in ["worker", "storage"]):
            return self.get_ssh_pass(hostname)

        host_ip = host_node.get_ip()
        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            host_ip,
            lab_config.get_admin_credentials().get_user_name(),
            lab_config.get_admin_credentials().get_password(),
            name=hostname,
            ssh_port=lab_config.get_ssh_port(hostname),
            jump_host=jump_host_config,
        )
        return connection

    def get_compute_ssh(self, compute_name: str) -> SSHConnection:
        """
        Gets an SSH connection to the 'Compute' node whose name is specified by the argument 'compute_name'.

        Establishes a real SSH session to the compute node by using the controller
        as a proxy via ProxyCommand. This allows full SSH functionality including SFTP.

        Args:
            compute_name (str): The name of the 'Compute' node.

        Returns:
            SSHConnection: the SSH connection to the 'Compute' node.
        """
        return self._get_proxy_ssh(compute_name)

    def get_storage_ssh(self, storage_name: str) -> SSHConnection:
        """
        Gets an SSH connection to the 'Storage' node whose name is specified by the argument 'storage_name'.

        Establishes a real SSH session to the storage node by using the controller
        as a proxy via ProxyCommand. This allows full SSH functionality including SFTP.

        Args:
            storage_name (str): The name of the 'Storage' node.

        Returns:
            SSHConnection: the SSH connection to the 'Storage' node.
        """
        return self._get_proxy_ssh(storage_name)

    def _get_proxy_ssh(self, host_name: str) -> SSHConnection:
        """
        Gets a real SSH connection to a node by proxying through the active controller.

        Uses paramiko's ProxyCommand to establish a direct SSH session to the target
        node through the controller. This bypasses AllowTcpForwarding restrictions
        and provides full SSH functionality including SFTP.

        Args:
            host_name (str): The hostname of the target node (e.g. 'compute-0').

        Returns:
            SSHConnection: A real SSH connection to the target node.
        """
        lab_config = self._get_lab_config()
        credentials = lab_config.get_admin_credentials()
        username = credentials.get_user_name()
        password = credentials.get_password()
        controller_ip = lab_config.get_floating_ip()

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_proxy_ssh_connection(
            target_host=host_name,
            target_username=username,
            target_password=password,
            first_jump_host=jump_host_config,
            second_jump_host=controller_ip,
            second_jump_username=username,
            second_jump_password=password,
        )

        return connection

    def get_ssh_pass(self, host_name: str) -> SSHConnection:
        """
        Gets an SSH connection to the node whose name is specified by the argument 'host_name'.

        Args:
            host_name (str): The name of the node.

        Returns:
            SSHConnection: the SSH connection to the node whose name is specified by the argument 'host_name'.

        """
        connection = self.get_active_controller_ssh()
        connection.set_name(host_name)
        lab_config = self._get_lab_config()
        credentials = lab_config.get_admin_credentials()
        # setup this connection to use ssh pass
        connection.setup_ssh_pass(host_name, credentials.get_user_name(), credentials.get_password())

        return connection

    def get_subcloud_ssh(self, subcloud_name: str) -> SSHConnection:
        """Gets an SSH connection to the 'Subcloud' node whose name is specified by the argument 'subcloud_name'.

        Args:
             subcloud_name (str): The name of the 'subcloud' node.

        Returns:
            SSHConnection: the SSH connection to the 'subcloud' node whose name is specified by the argument 'subcloud_name'.

        """
        lab_config = self._get_lab_config()
        subcloud_config: LabConfig = lab_config.get_subcloud(subcloud_name)

        if not subcloud_config:
            raise ValueError(f"There is no 'subcloud' node named {subcloud_name} defined in your config file.")

        jump_host_config = None
        if subcloud_config.is_use_jump_server():
            jump_host_config = subcloud_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            subcloud_config.get_floating_ip(),
            subcloud_config.get_admin_credentials().get_user_name(),
            subcloud_config.get_admin_credentials().get_password(),
            ssh_port=subcloud_config.get_ssh_port(),
            jump_host=jump_host_config,
        )

        return connection

    def get_subcloud_controller0_ssh(self, subcloud_name: str) -> SSHConnection:
        """Gets an SSH connection to the subcloud's controller-0 using its dedicated OAM IP.

        Use this instead of get_subcloud_ssh when the floating IP may not be active,
        such as immediately after a fresh deploy on a duplex subcloud where only
        controller-0 is up.

        Connects via proxy through the SC (and optionally a jump server):
        - With jump server: test runner -> jump server -> SC -> subcloud
        - Without jump server: test runner -> SC -> subcloud

        This is needed because the jump server (or test runner) may not have a
        direct route to the subcloud's OAM IP (only the SC does).

        Args:
            subcloud_name (str): The name of the subcloud.

        Returns:
            SSHConnection: SSH connection to controller-0 of the subcloud.

        Raises:
            ValueError: If the subcloud is not defined or has no controller-0 node.
        """
        lab_config = self._get_lab_config()
        subcloud_config: LabConfig = lab_config.get_subcloud(subcloud_name)

        if not subcloud_config:
            raise ValueError(f"There is no 'subcloud' node named {subcloud_name} defined in your config file.")

        controller_0 = subcloud_config.get_node("controller-0")
        if not controller_0:
            raise ValueError(f"Subcloud '{subcloud_name}' has no controller-0 node defined in the config.")

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_proxy_ssh_connection(
            target_host=controller_0.get_ip(),
            target_username=lab_config.get_admin_credentials().get_user_name(),
            target_password=lab_config.get_admin_credentials().get_password(),
            first_jump_host=jump_host_config,
            second_jump_host=lab_config.get_floating_ip(),
            second_jump_username=lab_config.get_admin_credentials().get_user_name(),
            second_jump_password=lab_config.get_admin_credentials().get_password(),
        )

        return connection

    def get_subcloud_host_ssh(self, subcloud_name: str, hostname: str) -> SSHConnection:
        """Gets an SSH connection to a named host of a subcloud, through the system controller.

        Works like get_subcloud_controller0_ssh, but for any host defined in the
        subcloud's config (for example controller-1).

        Args:
            subcloud_name (str): The name of the subcloud.
            hostname (str): The subcloud host to connect to.

        Returns:
            SSHConnection: SSH connection to the subcloud host.

        Raises:
            ValueError: If the subcloud or host is not defined in the config.
        """
        lab_config = self._get_lab_config()
        subcloud_config: LabConfig = lab_config.get_subcloud(subcloud_name)
        if not subcloud_config:
            raise ValueError(f"There is no 'subcloud' node named {subcloud_name} defined in your config file.")
        host_node = subcloud_config.get_node(hostname)
        if not host_node:
            raise ValueError(f"Subcloud '{subcloud_name}' has no '{hostname}' node defined in the config.")
        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()
        return SSHConnectionManager.create_proxy_ssh_connection(
            target_host=host_node.get_ip(),
            target_username=lab_config.get_admin_credentials().get_user_name(),
            target_password=lab_config.get_admin_credentials().get_password(),
            first_jump_host=jump_host_config,
            second_jump_host=lab_config.get_floating_ip(),
            second_jump_username=lab_config.get_admin_credentials().get_user_name(),
            second_jump_password=lab_config.get_admin_credentials().get_password(),
        )

    def get_subcloud_factory_ssh(self, subcloud_name: str, require_connected: bool = False) -> SSHConnection:
        """Gets an SSH connection to the subcloud using its factory IP and factory credentials.

        Uses factory_credentials from the subcloud config. Falls back to admin_credentials if not set.

        SSHConnectionManager.create_ssh_connection() does not raise when the connect fails; it
        returns an unconnected session. By default that session is returned as-is, which lets a
        caller that is waiting for the subcloud to come up poll it (for example with
        SSHConnection.is_reachable()). A caller that needs a working session right away should
        pass require_connected=True, so an unreachable subcloud fails here with a clear error
        instead of later with an unrelated one.

        Args:
            subcloud_name (str): The name of the 'subcloud' node.
            require_connected (bool): When True, raise if the session did not connect at the factory IP. Defaults to False.

        Returns:
            SSHConnection: the SSH connection to the subcloud at its factory IP.

        Raises:
            ValueError: If the subcloud is not defined in the config, or has no factory IP.
            KeywordException: If require_connected is True and the subcloud is not reachable over SSH at its factory IP.
        """
        lab_config = self._get_lab_config()
        subcloud_config: LabConfig = lab_config.get_subcloud(subcloud_name)

        if not subcloud_config:
            raise ValueError(f"There is no 'subcloud' node named {subcloud_name} defined in your config file.")

        factory_ip = subcloud_config.get_factory_ip()
        if not factory_ip:
            raise ValueError(f"No factory_ip is configured for subcloud '{subcloud_name}'; it is required to reach a factory-installed subcloud.")

        factory_creds = subcloud_config.get_factory_credentials()
        if factory_creds:
            username = factory_creds.get_user_name()
            password = factory_creds.get_password()
        else:
            username = subcloud_config.get_admin_credentials().get_user_name()
            password = subcloud_config.get_admin_credentials().get_password()

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            factory_ip,
            username,
            password,
            ssh_port=lab_config.get_ssh_port(),
            jump_host=jump_host_config,
        )

        if require_connected and not connection.is_connected:
            raise KeywordException(f"Subcloud '{subcloud_name}' is not reachable over SSH at factory IP {factory_ip}. Check that it is powered on and factory-installed, and that factory_ip and factory_credentials in the lab config are correct.")

        return connection

    def get_secondary_active_controller_ssh(self) -> SSHConnection:
        """Gets an SSH connection to the secondary active controller node.

        Returns:
            SSHConnection: the ssh for the secondary active controller
        """
        lab_config = self._get_lab_config()
        secondary_lab_config = lab_config.get_secondary_system_controller_config()

        if not secondary_lab_config:
            raise ValueError(f"There is no {secondary_lab_config} defined in your config file.")

        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        connection = SSHConnectionManager.create_ssh_connection(
            secondary_lab_config.get_floating_ip(),
            secondary_lab_config.get_admin_credentials().get_user_name(),
            secondary_lab_config.get_admin_credentials().get_password(),
            ssh_port=secondary_lab_config.get_ssh_port(),
            jump_host=jump_host_config,
        )

        return connection

    def ping_host(self, hostname: str, count: int = 3) -> bool:
        """Ping a host by hostname or IP address.

        Args:
            hostname (str): The hostname or IP address to ping.
            count (int): Number of ping packets.

        Returns:
            bool: True if ping succeeds, False otherwise.
        """
        connection = self.get_active_controller_ssh()
        cmd = f"ping -c {count} {hostname}"
        connection.send(cmd)
        return connection.get_return_code() == 0

    def test_ssh_connectivity(self, hostname: str) -> bool:
        """Test SSH connectivity to a host using lab credentials.

        Args:
            hostname (str): The hostname to test SSH connectivity to.

        Returns:
            bool: True if SSH connection succeeds, False otherwise.
        """
        connection = self.get_active_controller_ssh()
        lab_config = self._get_lab_config()
        connection.setup_ssh_pass(hostname, lab_config.get_admin_credentials().get_user_name(), lab_config.get_admin_credentials().get_password())
        connection.send("echo 'connection_test'")
        return connection.get_return_code() == 0

    @contextmanager
    def create_bmc_ssh_tunnel(self, host_name: str) -> Generator[SSHTunnel, None, None]:
        """Create an SSH tunnel to the bmc via the active controller.

        Use as a context manager to auto-close the tunnel:

            with keywords.create_bmc_ssh_tunnel("controller-0") as tunnel:
                # use tunnel
            # tunnel is automatically closed

             127.0.0.1:<local_port> <=> <bm_ip>:<bm_port>

        Args:
            host_name (str): The name of the bmc's host to create the tunnel to.

        Yields:
            SSHTunnel: ssh tunnel to bmc
        """
        lab_config = self._get_lab_config()
        node = lab_config.get_node(lab_node_name=host_name)
        if not node:
            raise KeywordException(f"Node not found: '{host_name}'")

        remote_host, remote_port = node.get_bm_ip(), node.get_bm_port()
        if not remote_host:
            raise KeywordException(f"BMC ip is not configured for host {host_name}")

        tunnel_info = SSHTunnelInfo(remote_host, remote_port)
        jump_host_config = None
        if lab_config.is_use_jump_server():
            jump_host_config = lab_config.get_jump_host_configuration()

        ssh_tunnel = SSHTunnel(
            tunnel_info=tunnel_info,
            host=lab_config.get_floating_ip(),
            ssh_port=lab_config.get_ssh_port(),
            username=lab_config.get_admin_credentials().get_user_name(),
            password=lab_config.get_admin_credentials().get_password(),
            jump_host_config=jump_host_config,
        )

        with ssh_tunnel as tunnel:
            yield tunnel
