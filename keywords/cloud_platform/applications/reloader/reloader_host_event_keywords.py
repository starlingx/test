"""Keywords that wait for the platform after a host event and prove a host booted exactly once."""

import socket
from typing import List, Optional

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.cloud_platform.applications.reloader.reloader_lifecycle_keywords import ReloaderLifecycleKeywords
from keywords.cloud_platform.applications.reloader.reloader_state_keywords import ReloaderStateKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.upgrade.application_health_keywords import ApplicationHealthKeywords
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.lease.kubectl_get_lease_keywords import KubectlGetLeaseKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords


class ReloaderHostEventKeywords(K8sBaseKeyword):
    """Wait for the platform and the application to come back after a host event, and count boots.

    The keyword holds one connection, which a host event can drop: build a new instance from a fresh
    active-controller connection after an event.
    """

    POLL_INTERVAL_SECONDS = 10
    SSH_TIMEOUT_SECONDS = 1800
    API_TIMEOUT_SECONDS = 600
    HOST_TIMEOUT_SECONDS = 1800
    RELOADER_READY_TIMEOUT_SECONDS = 900
    BMC_CONNECT_TIMEOUT_SECONDS = 10
    BOOT_LINE_MARKER = "Linux version"

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        super().__init__(ssh_connection)
        self.hosts = SystemHostListKeywords(ssh_connection)

    @staticmethod
    def is_active_ssh_reachable() -> bool:
        """Tell whether a connection to the active controller can be made now.

        Returns:
            bool: True when it can, False while the host is down or booting.
        """
        return LabConnectionKeywords().get_active_controller_ssh().is_reachable()

    @staticmethod
    def wait_for_active_ssh(timeout_seconds: int = SSH_TIMEOUT_SECONDS) -> SSHConnection:
        """Wait until SSH and the Kubernetes API answer on the active controller, and return a fresh connection.

        Args:
            timeout_seconds (int): upper bound of the wait for SSH.

        Returns:
            SSHConnection: a fresh connection to the active controller.
        """
        validate_equals_with_retry(ReloaderHostEventKeywords.is_active_ssh_reachable, True, "SSH must answer on the active controller", timeout=timeout_seconds, polling_sleep_time=ReloaderHostEventKeywords.POLL_INTERVAL_SECONDS)
        ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
        KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available(timeout=ReloaderHostEventKeywords.API_TIMEOUT_SECONDS)
        return ssh_connection

    @staticmethod
    def wait_for_host_return(host_name: str, uptime_before: int, timeout_seconds: int = HOST_TIMEOUT_SECONDS) -> SSHConnection:
        """Wait until a rebooted host is back with a lower uptime, and return a fresh active-controller connection.

        Args:
            host_name (str): the host that was rebooted.
            uptime_before (int): the uptime in seconds read before the event.
            timeout_seconds (int): upper bound of the wait for the host.

        Returns:
            SSHConnection: a fresh connection to the active controller.
        """
        returned = SystemHostRebootKeywords(ReloaderHostEventKeywords.wait_for_active_ssh()).wait_for_force_reboot(host_name, uptime_before, timeout_seconds)
        validate_equals(returned, True, f"{host_name} must return available and unlocked with a lower uptime")
        return LabConnectionKeywords().get_active_controller_ssh()

    def are_controllers_available(self) -> bool:
        """Tell whether every controller is unlocked, enabled and available.

        Returns:
            bool: True when they all are, False while the system commands still fail.
        """
        try:
            controllers = self.hosts.get_controllers()
        except Exception as error:  # noqa: BLE001 - system commands fail while services come back
            get_logger().log_info(f"Host list not readable yet: {type(error).__name__}: {error}")
            return False
        return bool(controllers) and all(c.get_administrative() == "unlocked" and c.get_operational() == "enabled" and c.get_availability() == "available" for c in controllers)

    def wait_for_controllers_available(self, timeout_seconds: int = HOST_TIMEOUT_SECONDS) -> None:
        """Wait until every controller is unlocked, enabled and available.

        Args:
            timeout_seconds (int): upper bound of the wait.
        """
        validate_equals_with_retry(self.are_controllers_available, True, "every controller must be unlocked, enabled and available", timeout=timeout_seconds, polling_sleep_time=self.POLL_INTERVAL_SECONDS)

    def is_reloader_ready(self) -> bool:
        """Tell whether the application is applied, all replicas are available and, on DX, a Lease has a holder.

        Returns:
            bool: True when it is, False while kubectl or the application list still fail or the pods are not ready.
        """
        try:
            reloader = ReloaderStateKeywords(self.ssh_connection)
            deployment = reloader.get_deployment()
            if not ApplicationHealthKeywords(self.ssh_connection).is_app_applied(ReloaderLifecycleKeywords.APP_NAME):
                return False
            if deployment.get_available_replicas() != deployment.get_replicas() or deployment.get_available_replicas() < 1:
                return False
            return len(self.hosts.get_controllers()) < 2 or bool(KubectlGetLeaseKeywords(self.ssh_connection).get_leases(ReloaderStateKeywords.NAMESPACE).get_lease_holders())
        except Exception as error:  # noqa: BLE001 - kubectl can fail while the platform comes back
            get_logger().log_info(f"Reloader not ready yet: {type(error).__name__}: {error}")
            return False

    def wait_for_reloader_ready(self, timeout_seconds: int = RELOADER_READY_TIMEOUT_SECONDS) -> None:
        """Wait until the application is applied and its replicas, and on DX its Lease, are ready.

        Args:
            timeout_seconds (int): upper bound of the wait.
        """
        validate_equals_with_retry(self.is_reloader_ready, True, "the Reloader replicas must be available (and, on DX, the Lease must have a holder)", timeout=timeout_seconds, polling_sleep_time=self.POLL_INTERVAL_SECONDS)

    @staticmethod
    def find_bmc_address(host_name: str) -> Optional[str]:
        """Return the BMC address of a host when the lab config is complete and the BMC answers over HTTPS.

        Args:
            host_name (str): the host.

        Returns:
            Optional[str]: the address to give the Redfish client, or None when the config is incomplete or the BMC does not answer.
        """
        node = ConfigurationManager.get_lab_config().get_node(host_name)
        if node is None or not node.get_bm_ip() or not node.get_bm_username() or not node.get_bm_password():
            return None
        try:
            with socket.create_connection((node.get_bm_ip(), node.get_bm_port()), timeout=ReloaderHostEventKeywords.BMC_CONNECT_TIMEOUT_SECONDS):
                pass
        except OSError as error:
            get_logger().log_info(f"The BMC of {host_name} does not answer from the runner: {type(error).__name__}")
            return None
        # The client puts "https://" in front; the default HTTPS port is left out and any other is appended.
        return node.get_bm_ip() if node.get_bm_port() in (0, 443) else f"{node.get_bm_ip()}:{node.get_bm_port()}"

    @classmethod
    def count_boot_lines(cls, kern_log_lines: List[str]) -> int:
        """Count the kernel boot lines of a log read.

        Args:
            kern_log_lines (List[str]): the lines the kernel log read printed.

        Returns:
            int: the number of lines that carry the kernel version banner, one per boot.

        Raises:
            KeywordException: if no boot line is found, because a booted host always has one and the read is then not readable.
        """
        count = len([line for line in kern_log_lines if cls.BOOT_LINE_MARKER in line])
        if count == 0:
            raise KeywordException("The kernel logs hold no boot line, so the number of boots cannot be read")
        return count

    def get_boot_count(self, host_name: str) -> int:
        """Count the boots a host has logged in /var/log/kern.log and its rotated files, and log its boot time.

        Args:
            host_name (str): the host to read.

        Returns:
            int: the number of boot lines.
        """
        host_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        output = host_ssh.send_as_sudo_non_interactive(f'zgrep -h "{self.BOOT_LINE_MARKER}" /var/log/kern.log*')
        self.validate_success_return_code(host_ssh)
        boot_count = self.count_boot_lines(output)
        get_logger().log_info(f"{host_name}: {boot_count} boot lines in the kernel logs, up since {''.join(host_ssh.send('uptime -s')).strip()}")
        return boot_count

    def validate_booted_once(self, host_name: str, boot_count_before: int) -> None:
        """Require that a host logged exactly one more boot than before the event.

        Args:
            host_name (str): the host that was rebooted.
            boot_count_before (int): the count read before the destructive command was sent.
        """
        validate_equals(self.get_boot_count(host_name) - boot_count_before, 1, f"{host_name} must have booted exactly once since the event")
