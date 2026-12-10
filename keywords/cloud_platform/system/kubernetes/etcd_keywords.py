import shlex
from typing import List

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.kubernetes.object.etcd_endpoint_health_output import EtcdEndpointHealthOutput
from keywords.cloud_platform.system.kubernetes.object.etcd_member_list_output import EtcdMemberListOutput
from keywords.linux.hosts.hosts_file_keywords import HostsFileKeywords
from keywords.linux.process_status.process_status_args_keywords import ProcessStatusArgsKeywords

ETCD_STAGE0_SYMLINK_PATH = "/var/lib/etcd/stage0"
ETCD_CLIENT_PORT = 2379
ETCDCTL_TLS_COMMAND = "etcdctl --cacert /etc/etcd/ca.crt --cert /etc/etcd/etcd-client.crt --key /etc/etcd/etcd-client.key"


class EtcdKeywords(BaseKeyword):
    """Keywords for etcd version inspection and cluster queries."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize EtcdKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def get_etcd_version(self) -> str:
        """Get the etcd version from the /var/lib/etcd/stage0 symlink target.

        Reads the symlink at /var/lib/etcd/stage0 and extracts the version
        from the target path. For example, if the symlink points to
        /var/lib/etcd/etcd-3.5.15/stage0, this returns 'etcd-3.5.15'.

        Returns:
            str: The etcd version directory name (e.g. 'etcd-3.5.15').
        """
        output = self.ssh_connection.send(f"readlink -f {shlex.quote(ETCD_STAGE0_SYMLINK_PATH)}")
        self.validate_success_return_code(self.ssh_connection)

        resolved_path = output.strip() if isinstance(output, str) else output[0].strip()
        # Path looks like /var/lib/etcd/etcd-3.5.15/stage0 — version is the parent dir name
        version = resolved_path.rsplit("/", 2)[-2]
        get_logger().log_info(f"Etcd version from symlink: {version}")
        return version

    def get_controller_endpoint(self, host_name: str) -> str:
        """Get the etcd client URL on a controller's cluster-host address.

        Args:
            host_name (str): Controller host name.

        Returns:
            str: Client URL of the member on that controller.
        """
        hosts_file = HostsFileKeywords(self.ssh_connection).get_hosts_file()
        return hosts_file.get_https_url_for_name(f"{host_name}-cluster-host", ETCD_CLIENT_PORT)

    def get_member_list(self, endpoint: str) -> EtcdMemberListOutput:
        """Get the members of the etcd cluster.

        Args:
            endpoint (str): Client URL of the member to query.

        Returns:
            EtcdMemberListOutput: Parsed member list.
        """
        output = self._run_etcdctl([endpoint], "member list -w json")
        self.validate_success_return_code(self.ssh_connection)
        return EtcdMemberListOutput(output)

    def get_endpoint_health(self, endpoints: List[str]) -> EtcdEndpointHealthOutput:
        """Get the health of each given etcd endpoint.

        etcdctl returns a non-zero code when any endpoint is unhealthy, so the
        return code is not validated here. Parsing fails if no result is returned.

        Args:
            endpoints (List[str]): Client URLs to check.

        Returns:
            EtcdEndpointHealthOutput: Parsed health of each endpoint.
        """
        output = self._run_etcdctl(endpoints, "endpoint health -w json")
        return EtcdEndpointHealthOutput(output)

    def put_key(self, endpoint: str, key: str, value: str) -> None:
        """Write a key through one etcd endpoint.

        Args:
            endpoint (str): Client URL to write through.
            key (str): Key name.
            value (str): Key value.
        """
        self._run_etcdctl([endpoint], f"put {shlex.quote(key)} {shlex.quote(value)}")
        self.validate_success_return_code(self.ssh_connection)

    def get_key_value(self, endpoint: str, key: str) -> str:
        """Read the value of a key through one etcd endpoint.

        Args:
            endpoint (str): Client URL to read through.
            key (str): Key name.

        Returns:
            str: The value, or an empty string if the key does not exist.
        """
        output = self._run_etcdctl([endpoint], f"get {shlex.quote(key)} --print-value-only")
        self.validate_success_return_code(self.ssh_connection)
        return "".join(output).strip()

    def delete_key(self, endpoint: str, key: str) -> None:
        """Delete a key through one etcd endpoint.

        Args:
            endpoint (str): Client URL to delete through.
            key (str): Key name.
        """
        self._run_etcdctl([endpoint], f"del {shlex.quote(key)}")
        self.validate_success_return_code(self.ssh_connection)

    def get_kube_apiserver_etcd_endpoints(self) -> List[str]:
        """Get the etcd endpoints the local kube-apiserver is configured with.

        Returns:
            List[str]: Values of the --etcd-servers argument.

        Raises:
            KeywordException: If the argument is not present.
        """
        arguments = ProcessStatusArgsKeywords(self.ssh_connection).get_process_arguments_as_string("kube-apiserver")
        for argument in arguments.split():
            if argument.startswith("--etcd-servers="):
                return argument.split("=", 1)[1].split(",")
        raise KeywordException("kube-apiserver has no --etcd-servers argument")

    def _run_etcdctl(self, endpoints: List[str], arguments: str) -> List[str]:
        """Run etcdctl with the client certificates.

        Args:
            endpoints (List[str]): Client URLs to connect to.
            arguments (str): etcdctl sub-command and its arguments.

        Returns:
            List[str]: Output lines.
        """
        endpoint_list = shlex.quote(",".join(endpoints))
        return self.ssh_connection.send_as_sudo_non_interactive(f"{ETCDCTL_TLS_COMMAND} --endpoints={endpoint_list} {arguments}")
