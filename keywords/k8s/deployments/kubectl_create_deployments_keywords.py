import shlex
from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubectlCreateDeploymentsKeywords(K8sBaseKeyword):
    """
    Keywords for creating deployments.
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection object.
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def create_deployment(self, deployment_name: str, image: str, replicas: Optional[int] = None, namespace: Optional[str] = None) -> None:
        """Create a deployment with the given name and image.

        Args:
            deployment_name (str): The deployment name.
            image (str): The container image to run.
            replicas (Optional[int]): Number of replicas. Defaults to the kubectl default.
            namespace (Optional[str]): The namespace. Defaults to the current namespace.
        """
        cmd = f"kubectl create deployment {shlex.quote(deployment_name)} --image={shlex.quote(image)}"
        if replicas is not None:
            cmd = f"{cmd} --replicas={replicas}"
        if namespace:
            cmd = f"{cmd} -n {shlex.quote(namespace)}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
