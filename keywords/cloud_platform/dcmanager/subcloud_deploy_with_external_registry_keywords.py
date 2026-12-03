from typing import List

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.dcmanager.bootstrap_values_keywords import BootstrapValuesKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_deploy_keywords import DCManagerSubcloudDeployKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.linux.ip.ip_route_keywords import IPRouteKeywords

# Path to the central cloud's bootstrap values, used as the source of registry config.
CENTRAL_BOOTSTRAP_FILE = "/home/sysadmin/localhost.yml"

# Fields copied from the central cloud bootstrap into a subcloud bootstrap.
REGISTRY_FIELDS: List[str] = ["docker_registries", "docker_no_proxy", "ssl_ca_cert"]


class SubcloudDeployWithExternalRegistryKeywords(BaseKeyword):
    """Keywords for deploying subclouds against an external container registry.

    Subclouds on IPv6 networks cannot reach an IPv4 external registry directly.
    The system controller holds a NAT64 route to that registry; these keywords
    replicate the equivalent route on the subcloud after install and before
    bootstrap, so image pulls succeed during bootstrap.

    Used by both single-subcloud and batch deployment tests.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize with an SSH connection to the system controller.

        Args:
            ssh_connection (SSHConnection): SSH connection to the system controller.
        """
        self.ssh_connection = ssh_connection

    def inject_registry_into_bootstrap(self, subcloud_name: str) -> str:
        """Copy the central cloud registry config into a subcloud's bootstrap values.

        Args:
            subcloud_name (str): Subcloud whose bootstrap values are updated.

        Returns:
            str: Path to the backup of the original bootstrap file, for restore in teardown.
        """
        return BootstrapValuesKeywords(self.ssh_connection).inject_central_registry_into_bootstrap(subcloud_name, CENTRAL_BOOTSTRAP_FILE, REGISTRY_FIELDS)

    def add_registry_route_to_subcloud(self, subcloud_name: str) -> None:
        """Add a NAT64 route to the external registry on an installed subcloud.

        Discovers the NAT64 route from the system controller and replicates it on
        the subcloud using the subcloud's own OAM gateway and interface, then
        confirms the registry is reachable.

        Call after the install phase and before the bootstrap phase. Does nothing
        when the subcloud's bootstrap values declare no external registry.

        Args:
            subcloud_name (str): Subcloud to add the route on.
        """
        bootstrap_values_kw = BootstrapValuesKeywords(self.ssh_connection)
        external_registry = bootstrap_values_kw.get_external_registry_from_bootstrap(subcloud_name)

        if not external_registry:
            get_logger().log_info(f"No external registry in bootstrap values for '{subcloud_name}', skipping route injection")
            return

        get_logger().log_info(f"External registry detected: {external_registry}")

        subcloud_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        subcloud_oam_ip = subcloud_config.get_first_controller().get_ip()
        password = subcloud_config.get_admin_credentials().get_password()

        ip_route_kw = IPRouteKeywords(self.ssh_connection)
        registry_ip = ip_route_kw.resolve_hostname(external_registry)
        nat64_prefix, gateway_suffix = ip_route_kw.get_nat64_route_details(registry_ip)
        oam_interface = bootstrap_values_kw.get_oam_interface_from_install_values(subcloud_name)
        oam_gateway = IPRouteKeywords.build_nat64_gateway(subcloud_oam_ip, gateway_suffix)
        get_logger().log_info(f"Subcloud: {subcloud_name}, OAM IP: {subcloud_oam_ip}, NAT64 prefix: {nat64_prefix}, GW: {oam_gateway}, IF: {oam_interface}")

        subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
        subcloud_route_kw = IPRouteKeywords(subcloud_ssh)
        subcloud_route_kw.add_ipv6_route(nat64_prefix, oam_gateway, oam_interface, subcloud_oam_ip, password)
        subcloud_route_kw.verify_connectivity_with_retry(registry_ip, f"Ping to external registry '{registry_ip}' from subcloud")

    def deploy_subcloud_phased_with_registry_routes(self, subcloud_name: str, release_id: str = None) -> None:
        """Deploy one subcloud with phased deploy and external registry route injection.

        Sequence: create -> install -> add route -> verify ping -> bootstrap -> config.

        Args:
            subcloud_name (str): Subcloud to deploy.
            release_id (str): Release ID for N-1/N-2 deployments. Defaults to None (N release).
        """
        if release_id:
            get_logger().log_info(f"Target release: {release_id}")

        dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(self.ssh_connection)

        get_logger().log_test_case_step(f"Create subcloud '{subcloud_name}'")
        dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name, release_id=release_id)

        get_logger().log_test_case_step(f"Install subcloud '{subcloud_name}'")
        dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, release_id=release_id)

        get_logger().log_test_case_step(f"Add route to external registry on subcloud '{subcloud_name}'")
        self.add_registry_route_to_subcloud(subcloud_name)

        get_logger().log_test_case_step(f"Bootstrap subcloud '{subcloud_name}'")
        dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)

        get_logger().log_test_case_step(f"Configure subcloud '{subcloud_name}'")
        dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name)

    def restore_bootstrap_values(self, backup_file: str, original_file: str) -> None:
        """Restore a subcloud's bootstrap values from backup.

        Args:
            backup_file (str): Path to the backup file.
            original_file (str): Original bootstrap file path to restore to.
        """
        BootstrapValuesKeywords(self.ssh_connection).restore_bootstrap_from_backup(backup_file, original_file)
