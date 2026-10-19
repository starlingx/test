from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword


class KubectlCreateClusterRoleBindingKeywords(K8sBaseKeyword):
    """Kubectl keywords for creating cluster role bindings."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection object.
            kubeconfig_path (str): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def create_clusterrolebinding_for_group(self, binding_name: str, clusterrole: str, group: str) -> None:
        """Create a cluster role binding for a group, replacing it if it already exists.

        Args:
            binding_name (str): Name of the cluster role binding.
            clusterrole (str): Name of the cluster role to bind.
            group (str): Group to bind the role to (e.g. '/wrcp-admin').
        """
        self.ssh_connection.send(self.k8s_config.export(f"kubectl delete clusterrolebinding {binding_name} --ignore-not-found"))
        cmd = f"kubectl create clusterrolebinding {binding_name} --clusterrole={clusterrole} --group={group}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info(f"ClusterRoleBinding '{binding_name}' created: {clusterrole} -> group {group}")

    def create_clusterrolebinding_for_serviceaccount(self, binding_name: str, clusterrole: str, serviceaccount: str, namespace: str) -> None:
        """Create a cluster role binding for a service account.

        Args:
            binding_name (str): Name of the cluster role binding.
            clusterrole (str): Name of the cluster role to bind.
            serviceaccount (str): Service account name.
            namespace (str): Namespace of the service account.
        """
        cmd = f"kubectl create clusterrolebinding {binding_name} --clusterrole={clusterrole} --serviceaccount={namespace}:{serviceaccount}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info(f"ClusterRoleBinding '{binding_name}' created: {clusterrole} -> serviceaccount {namespace}:{serviceaccount}")

    def create_clusterrolebinding_for_user(self, binding_name: str, clusterrole: str, user: str) -> None:
        """Create a cluster role binding for a user, replacing it if it already exists.

        Args:
            binding_name (str): Name of the cluster role binding.
            clusterrole (str): Name of the cluster role to bind.
            user (str): User identifier to bind the role to.
        """
        self.ssh_connection.send(self.k8s_config.export(f"kubectl delete clusterrolebinding {binding_name} --ignore-not-found"))
        cmd = f"kubectl create clusterrolebinding {binding_name} --clusterrole={clusterrole} --user={user}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info(f"ClusterRoleBinding '{binding_name}' created: {clusterrole} -> user {user}")

    def delete_clusterrolebinding(self, binding_name: str) -> None:
        """Delete a cluster role binding.

        Args:
            binding_name (str): Name of the cluster role binding to delete.
        """
        cmd = f"kubectl delete clusterrolebinding {binding_name} --ignore-not-found"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info(f"ClusterRoleBinding '{binding_name}' deleted.")

    def cleanup_clusterrolebinding(self, binding_name: str) -> None:
        """Best-effort delete of a cluster role binding for teardown.

        Unlike delete_clusterrolebinding, this does not validate the return code
        and never raises, so it is safe to register as a finalizer even when the
        target apiserver may be transiently unavailable (e.g. a subcloud
        kube-apiserver still restarting after an OIDC service-parameter apply).

        Args:
            binding_name (str): Name of the cluster role binding to delete.
        """
        cmd = f"kubectl delete clusterrolebinding {binding_name} --ignore-not-found"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        get_logger().log_info(f"Best-effort cleanup of ClusterRoleBinding '{binding_name}' attempted.")

    def clusterrolebinding_exists(self, binding_name: str) -> bool:
        """Return True when a cluster role binding with the given name exists.

        Args:
            binding_name (str): Name of the cluster role binding to check.

        Returns:
            bool: True if the cluster role binding exists, otherwise False.
        """
        cmd = f"kubectl get clusterrolebinding {binding_name} -o jsonpath='{{.metadata.name}}' --ignore-not-found"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        # Exact match on a whole output line, so a longer name (e.g. '<name>-2') or an echoed
        # command line containing the name is not mistaken for the binding.
        lines = output if isinstance(output, list) else str(output).splitlines()
        return any(line.strip() == binding_name for line in lines)
