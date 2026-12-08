"""Keywords for inspecting and controlling the kube-apiserver static pod."""

import re
import shlex
from typing import Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords
from keywords.linux.pkill.pkill_keywords import PkillKeywords
from keywords.linux.ss.ss_keywords import SsKeywords
from keywords.network.ip_address_keywords import IPAddressKeywords

KUBE_APISERVER_MANIFEST_PATH = "/etc/kubernetes/manifests/kube-apiserver.yaml"
KUBE_APISERVER_DISABLED_MANIFEST_PATH = f"{KUBE_APISERVER_MANIFEST_PATH}.disabled"
KUBE_APISERVER_DIRECT_PORT = 16443
KUBE_APISERVER_PROCESS_NAME = "kube-apiserver"


class KubeApiserverKeywords(BaseKeyword):
    """Keywords for the kube-apiserver static pod manifest and its listening socket."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """
        Initialize KubeApiserverKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the host.
        """
        self.ssh_connection = ssh_connection

    def get_bind_address(self, host_name: str) -> Optional[str]:
        """
        Gets the address of the '--bind-address' flag of the kube-apiserver manifest of the host.

        Args:
            host_name (str): the name of the host, used for logging purposes.

        Returns:
            Optional[str]: the normalized address of the flag, or None when the manifest does not declare it.
        """
        return self._get_flag_address(host_name, "--bind-address")

    def get_advertise_address(self, host_name: str) -> Optional[str]:
        """
        Gets the address of the '--advertise-address' flag of the kube-apiserver manifest of the host.

        Some StarlingX builds only set this flag to pin the apiserver to the cluster-host address of the
        controller, so that it does not conflict with the HAProxy frontend that load balances across both
        controllers.

        Args:
            host_name (str): the name of the host, used for logging purposes.

        Returns:
            Optional[str]: the normalized address of the flag, or None when the manifest does not declare it.
        """
        return self._get_flag_address(host_name, "--advertise-address")

    def _get_flag_address(self, host_name: str, flag: str) -> Optional[str]:
        """
        Gets the address of one flag of the kube-apiserver manifest.

        Only a manifest line that is the flag itself is read, written as a list item such as
        '- --bind-address=192.168.206.2', so a comment or another argument that mentions the flag is ignored.

        Args:
            host_name (str): the name of the host, used for logging purposes.
            flag (str): the flag to read, for example '--bind-address'.

        Returns:
            Optional[str]: the normalized address of the flag, or None when the manifest does not declare it.
        """
        manifest_content = FileKeywords(self.ssh_connection).read_file_with_sudo(KUBE_APISERVER_MANIFEST_PATH)
        flag_pattern = re.compile(rf"^(?:-\s+)?[\"']?{re.escape(flag)}=(?P<address>[^\"']*)[\"']?\s*$")
        matches = [flag_pattern.match(line.strip()) for line in manifest_content]
        addresses = [match.group("address").strip() for match in matches if match]
        if not addresses:
            get_logger().log_info(f"{host_name} - {KUBE_APISERVER_MANIFEST_PATH} does not declare {flag}")
            return None

        validate_equals(len(addresses), 1, f"Validate that a single {flag} flag was found in {KUBE_APISERVER_MANIFEST_PATH} on {host_name}")
        get_logger().log_info(f"{host_name} - kube-apiserver {flag} is {addresses[0]}")
        return IPAddressKeywords.normalize_ip_address(addresses[0])

    def get_etcd_servers(self, host_name: str) -> list[str]:
        """
        Gets the etcd server endpoints configured in the kube-apiserver manifest on the host.

        The kube-apiserver static pod manifest has a '--etcd-servers' flag that lists the etcd endpoints
        the apiserver connects to, as a comma-separated list of URLs.

        Args:
            host_name (str): the name of the host, used for logging purposes.

        Returns:
            list[str]: the etcd endpoint URLs from the --etcd-servers flag.
        """
        manifest_content = FileKeywords(self.ssh_connection).read_file_with_sudo(KUBE_APISERVER_MANIFEST_PATH)
        etcd_servers_entries = list(filter(lambda line: "--etcd-servers=" in line, manifest_content))
        validate_equals(
            len(etcd_servers_entries),
            1,
            f"Validate that a single --etcd-servers flag was found in {KUBE_APISERVER_MANIFEST_PATH} on {host_name}",
        )
        etcd_servers_value = etcd_servers_entries[0].split("--etcd-servers=", 1)[1].strip().strip('"')
        endpoints = [ep.strip() for ep in etcd_servers_value.split(",") if ep.strip()]
        get_logger().log_info(f"{host_name} - kube-apiserver --etcd-servers: {endpoints}")
        return endpoints

    def disable_manifest(self) -> None:
        """
        Disables the kube-apiserver static pod by moving its manifest out of the manifests directory.

        kubelet stops the static pod once its manifest is removed from the manifests directory, so
        renaming the manifest to a '.disabled' sibling takes the kube-apiserver of that host down while
        leaving the manifest available to be restored later.
        """
        FileKeywords(self.ssh_connection).move_file(KUBE_APISERVER_MANIFEST_PATH, KUBE_APISERVER_DISABLED_MANIFEST_PATH, sudo=True)

    def is_manifest_disabled(self) -> bool:
        """
        Returns whether the kube-apiserver manifest is currently moved out of the manifests directory.

        Returns:
            bool: True when the '.disabled' sibling of the manifest exists, False otherwise.
        """
        self.ssh_connection.send_as_sudo(f"test -e {shlex.quote(KUBE_APISERVER_DISABLED_MANIFEST_PATH)}")
        return self.ssh_connection.get_return_code() == 0

    def restore_manifest(self) -> None:
        """
        Restores the kube-apiserver static pod by moving its manifest back into the manifests directory.

        kubelet starts the static pod again once its manifest is back in the manifests directory, which
        undoes a previous disable_manifest call.
        """
        if not self.is_manifest_disabled():
            get_logger().log_info(f"{KUBE_APISERVER_DISABLED_MANIFEST_PATH} does not exist, so there is no manifest to restore")
            return

        FileKeywords(self.ssh_connection).move_file(KUBE_APISERVER_DISABLED_MANIFEST_PATH, KUBE_APISERVER_MANIFEST_PATH, sudo=True)

    def is_listening(self, host_name: str) -> bool:
        """
        Returns whether the kube-apiserver of the host is listening on its direct port.

        Args:
            host_name (str): the name of the host, used for logging purposes.

        Returns:
            bool: True when a socket is listening on the kube-apiserver direct port, False otherwise.
        """
        sockets = SsKeywords(self.ssh_connection).get_listening_sockets(host_name)
        return any(listening_socket.get_port() == KUBE_APISERVER_DIRECT_PORT for listening_socket in sockets)

    def kill_process(self) -> None:
        """
        Kills the kube-apiserver process of the host.

        The kube-apiserver runs as a static pod, so kubelet restarts the process on its own after it is killed.
        The process is matched by its name rather than by its command line, so the shell and sudo wrappers of
        the kill command, whose command lines contain the same text, are not matched.
        """
        PkillKeywords(self.ssh_connection).pkill_signal("KILL", KUBE_APISERVER_PROCESS_NAME)

    def is_process_running(self) -> bool:
        """
        Returns whether the kube-apiserver process is running on the host.

        Returns:
            bool: True when a kube-apiserver process is running, False otherwise.
        """
        return self.get_process_pid() != ""

    def get_process_pid(self) -> str:
        """
        Gets the pid of the kube-apiserver process of the host.

        Returns:
            str: the pid of the first kube-apiserver process, or an empty string when none is running.
        """
        # get_pids keeps only the numeric lines of the output, so the echoed command and the prompt are never read as a pid.
        process_ids = PgrepKeywords(self.ssh_connection).get_pids(KUBE_APISERVER_PROCESS_NAME)
        return process_ids[0] if process_ids else ""
