import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.pods.object.kubectl_exec_os_release_output import KubectlExecOSReleaseOutput


class KubectlExecInPodsKeywords(K8sBaseKeyword):
    """
    Keywords for Exec in pods
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None) -> None:
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def run_pod_exec_cmd(
        self,
        pod_name: str,
        cmd: str,
        options: str = "",
        ignore_error: bool = False,
        command_timeout: int = None,
    ) -> str:
        """
        Executes the given command in the pod

        Args:
            pod_name (str): the name of the pod
            cmd (str): the cmd to execute
            options (str): options
            ignore_error (bool): when False (default), a non-zero return code raises via
                validate_success_return_code. When True, the return code is not asserted, so
                callers can inspect it themselves (e.g. to retry transient exec failures).
            command_timeout (int): timeout in seconds for this single exec. Defaults to None, which
                uses the SSH layer default (60 seconds). A command that exceeds the timeout is re-sent
                by the SSH layer, so long-running commands (e.g. filling a volume) must set this.

        Returns:
            str: the output

        """
        kubectl_cmd = f"kubectl exec {options} {pod_name} -- {cmd}"

        if command_timeout is None:
            output = self.ssh_connection.send(self.k8s_config.export(kubectl_cmd))
        else:
            output = self.ssh_connection.send(self.k8s_config.export(kubectl_cmd), command_timeout=command_timeout)
        if not ignore_error:
            self.validate_success_return_code(self.ssh_connection)

        return output

    def exec_calicoctl_apply(self, pod_name: str, namespace: str, config_file: str):
        """
        exec_calicoctl_apply

        Args:
            pod_name (str): the name of the pod
            namespace (str): namespace
            config_file (str): config file

        """
        self.ssh_connection.send(self.k8s_config.export(f"kubectl exec {pod_name} -n {namespace} -i -- calicoctl apply -f {config_file}"))

    def get_os_release(self, pod_name: str) -> KubectlExecOSReleaseOutput:
        """
        Gets the os-release content from the given pod.

        Args:
            pod_name (str): the name of the pod

        Returns:
            KubectlExecOSReleaseOutput: Parsed OS release information

        """
        output = self.run_pod_exec_cmd(pod_name, "cat /etc/os-release")
        return KubectlExecOSReleaseOutput(output)

    def get_if_inet6(self, pod_name: str) -> str:
        """
        Gets the /proc/net/if_inet6 content from the given pod.

        Args:
            pod_name (str): the name of the pod

        Returns:
            str: the output of cat /proc/net/if_inet6

        """
        return self.run_pod_exec_cmd(pod_name, "cat /proc/net/if_inet6")

    def write_file_in_pod(self, pod_name: str, file_path: str, content: str) -> None:
        """
        Writes the content to a file in the given pod and syncs it to disk.

        Args:
            pod_name (str): the name of the pod
            file_path (str): the path of the file in the pod
            content (str): the content to write
        """
        write_cmd = f"echo {shlex.quote(content)} > {shlex.quote(file_path)} && sync"
        self.run_pod_exec_cmd(pod_name, f"sh -c {shlex.quote(write_cmd)}")

    def read_file_in_pod(self, pod_name: str, file_path: str) -> str:
        """
        Reads the content of a file in the given pod.

        Args:
            pod_name (str): the name of the pod
            file_path (str): the path of the file in the pod

        Returns:
            str: the content of the file
        """
        # run_pod_exec_cmd returns the output as a list of lines; join it so callers get a str.
        output = self.run_pod_exec_cmd(pod_name, f"cat {shlex.quote(file_path)}")
        return "".join(output)
