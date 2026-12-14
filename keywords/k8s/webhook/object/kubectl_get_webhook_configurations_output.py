import json

from keywords.k8s.webhook.object.kubectl_webhook_configuration_object import KubectlWebhookConfigurationObject


class KubectlGetWebhookConfigurationsOutput:
    """Parsed output of 'kubectl get validatingwebhookconfigurations|mutatingwebhookconfigurations -o json'."""

    def __init__(self, kubectl_get_webhook_configurations_output: str | list[str]):
        """Constructor.

        Args:
            kubectl_get_webhook_configurations_output (str | list[str]): Raw JSON output, a List of configurations.
        """
        output = kubectl_get_webhook_configurations_output
        text = "".join(output) if isinstance(output, list) else output
        self._configurations: list[KubectlWebhookConfigurationObject] = []
        for item in json.loads(text).get("items", []):
            # 'webhooks' is omitted or null when a configuration has no entries
            webhook_names = [webhook.get("name", "") for webhook in item.get("webhooks") or []]
            self._configurations.append(KubectlWebhookConfigurationObject(item["metadata"]["name"], item.get("kind", ""), webhook_names))

    def get_webhook_configurations(self) -> list[KubectlWebhookConfigurationObject]:
        """Get all configurations in the output.

        Returns:
            list[KubectlWebhookConfigurationObject]: The configurations.
        """
        return list(self._configurations)

    def get_webhook_configuration(self, name: str) -> KubectlWebhookConfigurationObject | None:
        """Get one configuration by name.

        Args:
            name (str): Configuration name.

        Returns:
            KubectlWebhookConfigurationObject | None: The configuration, or None if it is not in the output.
        """
        return next((configuration for configuration in self._configurations if configuration.get_name() == name), None)
