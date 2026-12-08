"""Keywords for controlling the fixed etcd members."""

from urllib.parse import urlparse

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.etcd.etcd_address_keywords import EtcdAddressKeywords
from keywords.cloud_platform.etcd.etcd_keywords import EtcdKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

ETCD_FIXED_SERVICE_NAME = "etcd-fixed.service"
# The process monitor (pmond) restarts etcd-fixed a few seconds after it stops, so a member is stopped and started through
# pmond. 'pmon-stop' makes pmond stop monitoring the process and kill it, and 'pmon-start' makes pmond start it again and
# resume monitoring. pmond ignores 'pmon-start' when the process is already running.
ETCD_FIXED_PMON_PROCESS_NAME = "etcd-fixed"
PMON_STOP_COMMAND = "/usr/local/sbin/pmon-stop"
PMON_START_COMMAND = "/usr/local/sbin/pmon-start"
ETCD_FIXED_MEMBER_NAME_PREFIX = "fixed-"


class EtcdFixedMemberKeywords(BaseKeyword):
    """
    Keywords for starting and stopping the fixed etcd members

    Each controller runs a single 'etcd-fixed.service', which is the fixed member of that controller. The
    controller that hosts a fixed member is found from the etcd member list, by matching the client url of the
    member with the cluster-host unit address of each controller. The result is kept by the instance, so an
    instance created while the cluster is healthy keeps working after the cluster lost its quorum, when the
    member list can no longer be read.
    """

    def __init__(self, ssh_connection: SSHConnection, endpoints: list[str] | None = None) -> None:
        """
        Initialize EtcdFixedMemberKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the active controller.
            endpoints (list[str] | None): the client urls of every expected etcd member, defaults to the local endpoint.
        """
        self.ssh_connection = ssh_connection
        self.endpoints = endpoints
        self.fixed_member_hosts: dict[int, str] = {}
        self.host_connections: dict[str, SSHConnection] = {}

    def get_fixed_member_host_name(self, fixed_index: int) -> str:
        """
        Gets the name of the controller that hosts the fixed etcd member with the given index.

        Args:
            fixed_index (int): the fixed member index, for example 1 for the member named 'fixed-1'.

        Returns:
            str: the host name of the controller that hosts the fixed member.

        Raises:
            KeywordException: if no controller hosts a fixed member with that index.
        """
        if not self.fixed_member_hosts:
            self.fixed_member_hosts = self._find_fixed_member_hosts()

        if fixed_index not in self.fixed_member_hosts:
            raise KeywordException(f"No controller hosts the fixed etcd member {ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index}, the fixed members are on {self.fixed_member_hosts}")
        return self.fixed_member_hosts[fixed_index]

    def _find_fixed_member_hosts(self) -> dict[int, str]:
        """
        Finds the controller that hosts each fixed etcd member.

        Returns:
            dict[int, str]: the host name of the controller, for each fixed member index.
        """
        members = EtcdKeywords(self.ssh_connection, endpoints=self.endpoints).get_member_list().get_members()
        unit_addresses_by_host = EtcdAddressKeywords(self.ssh_connection).get_cluster_host_addresses().get_unit_addresses_by_host()

        fixed_member_hosts: dict[int, str] = {}
        for member in members:
            if not member.get_name().startswith(ETCD_FIXED_MEMBER_NAME_PREFIX):
                continue
            fixed_index = int(member.get_name()[len(ETCD_FIXED_MEMBER_NAME_PREFIX) :])
            client_addresses = [IPAddressKeywords.normalize_ip_address(urlparse(url).hostname) for url in member.get_client_urls()]
            for host_name, unit_addresses in unit_addresses_by_host:
                if any(address in client_addresses for address in unit_addresses):
                    fixed_member_hosts[fixed_index] = host_name

        get_logger().log_info(f"The fixed etcd members are hosted on {fixed_member_hosts}")
        return fixed_member_hosts

    def _get_host_ssh(self, host_name: str) -> SSHConnection:
        """
        Gets the ssh connection to the given controller, opening it only the first time it is needed.

        The connection is reused by every stop and start of a member, so a teardown that starts a member
        does not open another ssh session to the controller.

        Args:
            host_name (str): the name of the controller.

        Returns:
            SSHConnection: the ssh connection to the controller.
        """
        if host_name not in self.host_connections:
            self.host_connections[host_name] = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        return self.host_connections[host_name]

    def stop_fixed_member(self, fixed_index: int) -> None:
        """
        Stops the fixed etcd member with the given index and keeps it stopped until start_fixed_member is called.

        pmond is asked to stop monitoring the process first, because it would otherwise restart the member a few
        seconds after it stops. pmond kills the process when it stops monitoring it, and systemd would then restart
        the service on its own, so the service is also stopped through systemd. pmond starts the member again on its
        own 30 minutes after the stop request, so a member that a failed test leaves stopped does not stay down.

        Args:
            fixed_index (int): the fixed member index.
        """
        host_name = self.get_fixed_member_host_name(fixed_index)
        get_logger().log_info(f"Stopping {ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index} by stopping {ETCD_FIXED_SERVICE_NAME} on {host_name} through pmond and systemd")
        host_ssh = self._get_host_ssh(host_name)
        host_ssh.send_as_sudo(f"{PMON_STOP_COMMAND} {ETCD_FIXED_PMON_PROCESS_NAME}")
        self.validate_success_return_code(host_ssh)
        host_ssh.send_as_sudo(f"systemctl stop {ETCD_FIXED_SERVICE_NAME}")
        self.validate_success_return_code(host_ssh)

    def start_fixed_member(self, fixed_index: int) -> None:
        """
        Starts the fixed etcd member with the given index through pmond, which also resumes monitoring it.

        pmond ignores the request when the member is already running, so it is safe to call from a teardown that
        runs whether or not the member was stopped.

        Args:
            fixed_index (int): the fixed member index.
        """
        host_name = self.get_fixed_member_host_name(fixed_index)
        get_logger().log_info(f"Starting {ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index} by starting {ETCD_FIXED_PMON_PROCESS_NAME} on {host_name} through pmond")
        host_ssh = self._get_host_ssh(host_name)
        host_ssh.send_as_sudo(f"{PMON_START_COMMAND} {ETCD_FIXED_PMON_PROCESS_NAME}")
        self.validate_success_return_code(host_ssh)

    def get_fixed_index_for_host(self, host_name: str) -> int:
        """
        Gets the index of the fixed etcd member that runs on the given controller.

        Args:
            host_name (str): the name of the controller, for example 'controller-1'.

        Returns:
            int: the fixed member index.

        Raises:
            KeywordException: if no fixed etcd member is hosted on the controller.
        """
        if not self.fixed_member_hosts:
            self.fixed_member_hosts = self._find_fixed_member_hosts()

        fixed_indexes = [fixed_index for fixed_index, member_host in self.fixed_member_hosts.items() if member_host == host_name]
        if not fixed_indexes:
            raise KeywordException(f"No fixed etcd member is hosted on {host_name}, the fixed members are hosted on {self.fixed_member_hosts}")
        return fixed_indexes[0]

    def get_fixed_member_pid(self, fixed_index: int) -> str:
        """
        Gets the process id of the fixed etcd member with the given index.

        Args:
            fixed_index (int): the fixed member index.

        Returns:
            str: the main process id of etcd-fixed.service, or "0" when the service is not running.
        """
        host_name = self.get_fixed_member_host_name(fixed_index)
        host_ssh = self._get_host_ssh(host_name)
        output = host_ssh.send(f"systemctl show --property=MainPID --value {ETCD_FIXED_SERVICE_NAME}")
        self.validate_success_return_code(host_ssh)
        output_lines = output if isinstance(output, list) else output.splitlines()
        process_ids = [line.strip() for line in output_lines if line.strip().isdigit()]
        if not process_ids:
            raise KeywordException(f"Could not read the main process id of {ETCD_FIXED_SERVICE_NAME} on {host_name} from: {output}")
        get_logger().log_info(f"{ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index} on {host_name} has main process id {process_ids[0]}")
        return process_ids[0]

    def kill_fixed_member(self, fixed_index: int) -> None:
        """
        Kills the process of the fixed etcd member with the given index with SIGKILL.

        Only the main process of etcd-fixed.service is signalled, so the floating etcd member that runs
        on the active controller is not touched. The service is configured with Restart=on-failure, so
        systemd starts the member again on its own.

        Args:
            fixed_index (int): the fixed member index.
        """
        host_name = self.get_fixed_member_host_name(fixed_index)
        get_logger().log_info(f"Killing {ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index} by sending SIGKILL to {ETCD_FIXED_SERVICE_NAME} on {host_name}")
        host_ssh = self._get_host_ssh(host_name)
        host_ssh.send_as_sudo(f"systemctl kill --kill-whom=main --signal=SIGKILL {ETCD_FIXED_SERVICE_NAME}")
        self.validate_success_return_code(host_ssh)
