from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.delete_resource.kubectl_delete_resource_keywords import KubectlDeleteResourceKeywords
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.webhook.object.kubectl_get_mutating_webhook_output import KubectlGetMutatingWebhookOutput


class KubectlMutatingWebhookKeywords(K8sBaseKeyword):
    """Keywords for mutating admission webhook configurations, which are cluster scoped."""

    RESOURCE_TYPE = "mutatingwebhookconfiguration"

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None):
        """Initialize the keyword class.

        Args:
            ssh_connection (SSHConnection): SSH connection object.
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses the default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)
        self.kubectl_delete = KubectlDeleteResourceKeywords(ssh_connection, kubeconfig_path)

    def get_mutating_webhooks(self) -> KubectlGetMutatingWebhookOutput:
        """Get every mutating webhook configuration of the cluster.

        Returns:
            KubectlGetMutatingWebhookOutput: The parsed webhooks.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get {self.RESOURCE_TYPE} -o json"))
        self.validate_success_return_code(self.ssh_connection)
        return KubectlGetMutatingWebhookOutput(output)

    def delete_webhooks_targeting(self, namespaces: list[str]) -> list[str]:
        """Delete the webhook configurations that call a service in any of the given namespaces.

        Removing an application can leave its cluster scoped webhook configuration behind, pointing at a namespace
        that no longer exists.

        Args:
            namespaces (list[str]): The namespaces whose webhooks are deleted.

        Returns:
            list[str]: The names of the configurations that were deleted.
        """
        names = self.get_mutating_webhooks().get_configuration_names_targeting(namespaces)
        for name in names:
            self.kubectl_delete.delete_resource(self.RESOURCE_TYPE, name)
        return names
