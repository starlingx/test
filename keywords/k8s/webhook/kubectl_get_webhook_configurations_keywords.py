from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.webhook.object.kubectl_get_webhook_configurations_output import KubectlGetWebhookConfigurationsOutput


class KubectlGetWebhookConfigurationsKeywords(K8sBaseKeyword):
    """Keywords to list the cluster's validating and mutating admission webhook configurations."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def get_validating_webhook_configurations(self) -> KubectlGetWebhookConfigurationsOutput:
        """List the validating webhook configurations.

        Returns:
            KubectlGetWebhookConfigurationsOutput: The parsed configurations.
        """
        return self._get_webhook_configurations("validatingwebhookconfigurations")

    def get_mutating_webhook_configurations(self) -> KubectlGetWebhookConfigurationsOutput:
        """List the mutating webhook configurations.

        Returns:
            KubectlGetWebhookConfigurationsOutput: The parsed configurations.
        """
        return self._get_webhook_configurations("mutatingwebhookconfigurations")

    def _get_webhook_configurations(self, resource_type: str) -> KubectlGetWebhookConfigurationsOutput:
        """List webhook configurations of one resource type as JSON.

        Args:
            resource_type (str): 'validatingwebhookconfigurations' or 'mutatingwebhookconfigurations'.

        Returns:
            KubectlGetWebhookConfigurationsOutput: The parsed configurations.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get {resource_type} -o json"))
        self.validate_success_return_code(self.ssh_connection)
        return KubectlGetWebhookConfigurationsOutput(output)
