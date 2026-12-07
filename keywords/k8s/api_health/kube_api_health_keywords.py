from typing import Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubeApiHealthKeywords(K8sBaseKeyword):
    """
    Keywords for checking whether the Kubernetes API server is functional.

    Provides a generic "is the kube API up" probe that other tests can reuse,
    rather than duplicating the check inside individual test modules.
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None) -> None:
        """
        Initialize the KubeApiHealthKeywords class.

        Args:
            ssh_connection (SSHConnection): An SSH connection object to the target system.
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def is_api_functional(self) -> bool:
        """
        Verifies that the Kubernetes API is functional by querying the /readyz endpoint.

        The result is judged by the exit status of kubectl, not by searching the output text,
        because a failing probe still prints lines such as "[+]ping ok".

        Returns:
            bool: True if the API responds successfully, False otherwise.
        """
        try:
            # /readyz is the canonical API readiness probe and does not require list-pods RBAC
            # (which kubernetes-admin may lack), so it tests API availability without conflating
            # it with authorization.
            self.ssh_connection.send(self.k8s_config.export("kubectl get --raw=/readyz"))
            return self.ssh_connection.get_return_code() == 0
        except KeywordException as exception:
            get_logger().log_error(f"API check failed: {exception}")
            return False
