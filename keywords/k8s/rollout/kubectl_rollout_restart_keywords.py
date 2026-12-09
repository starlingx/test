from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubectlRolloutRestartKeywords(K8sBaseKeyword):
    """
    Keyword class for kubectl rollout restart operations
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target system.
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def rollout_restart_deployment(self, namespace: str) -> str:
        """Restart all deployments in the specified namespace using rollout restart.

        Args:
            namespace (str): The namespace containing the deployments to restart

        Returns:
            str: The output from the kubectl rollout restart command
        """
        cmd = f"kubectl -n {namespace} rollout restart deploy"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

        return output

    def rollout_restart_daemonset(self, namespace: str, daemonset_name: str) -> str:
        """Restart a specific daemonset in the given namespace using rollout restart.

        Args:
            namespace (str): The namespace containing the daemonset.
            daemonset_name (str): The name of the daemonset to restart.

        Returns:
            str: The output from the kubectl rollout restart command.
        """
        cmd = f"kubectl -n {namespace} rollout restart daemonset {daemonset_name}"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

        return output

    def rollout_status_daemonset(self, namespace: str, daemonset_name: str, timeout_seconds: int = 180) -> str:
        """Wait for a daemonset rollout to complete in the given namespace.

        Args:
            namespace (str): The namespace containing the daemonset.
            daemonset_name (str): The name of the daemonset to wait on.
            timeout_seconds (int): Seconds to wait for the rollout to finish. Defaults to 180.

        Returns:
            str: The output from the kubectl rollout status command.
        """
        cmd = f"kubectl -n {namespace} rollout status daemonset {daemonset_name} --timeout={timeout_seconds}s"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

        return output
