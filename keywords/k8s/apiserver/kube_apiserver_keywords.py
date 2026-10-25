"""Keywords for inspecting and controlling the kube-apiserver static pod."""

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords
from keywords.linux.pkill.pkill_keywords import PkillKeywords
from keywords.linux.ss.ss_keywords import SsKeywords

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
