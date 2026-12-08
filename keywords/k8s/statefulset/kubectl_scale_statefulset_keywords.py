from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubectlScaleStatefulsetKeywords(K8sBaseKeyword):
    """Keyword class for scaling StatefulSets."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None):
        """Initialize the keyword class.

        Args:
            ssh_connection (SSHConnection): SSH connection object.
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses the default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def scale_statefulset(self, statefulset_name: str, replicas: int, namespace: Optional[str] = None) -> str:
        """Scale the given StatefulSet to the specified number of replicas.

        Args:
            statefulset_name (str): The StatefulSet name.
            replicas (int): Number of replicas.
            namespace (Optional[str]): The namespace. If None, the default namespace is used.

        Returns:
            str: The output of the scale command.
        """
        cmd = f"kubectl scale statefulset {statefulset_name} --replicas={replicas}"
        if namespace:
            cmd = f"{cmd} -n {namespace}"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return output
