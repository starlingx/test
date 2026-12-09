import json
from typing import Union

from keywords.k8s.webhook.object.kubectl_webhook_target_object import KubectlWebhookTargetObject


class KubectlGetMutatingWebhookOutput:
    """Parse the JSON output of ``kubectl get mutatingwebhookconfiguration -o json``."""

    def __init__(self, command_output: Union[str, list[str]]):
        """Initialize the output parser.

        Args:
            command_output (Union[str, list[str]]): The command output; it may hold warning lines before the JSON.
        """
        raw = "".join(command_output) if isinstance(command_output, list) else command_output
        start = raw.find("{")
        self.webhooks: list[KubectlWebhookTargetObject] = []
        if start < 0:
            return
        for item in json.loads(raw[start:]).get("items", []):
            configuration_name = item.get("metadata", {}).get("name", "")
            for webhook in item.get("webhooks", []):
                service = webhook.get("clientConfig", {}).get("service", {})
                self.webhooks.append(KubectlWebhookTargetObject(configuration_name, webhook.get("name", ""), service.get("namespace", ""), service.get("name", "")))

    def get_webhooks(self) -> list[KubectlWebhookTargetObject]:
        """Get every webhook of every configuration.

        Returns:
            list[KubectlWebhookTargetObject]: The webhooks, one entry per webhook.
        """
        return self.webhooks

    def get_configuration_names_targeting(self, namespaces: list[str]) -> list[str]:
        """Get the webhook configurations that call a service in any of the given namespaces.

        Args:
            namespaces (list[str]): The namespaces to match.

        Returns:
            list[str]: The sorted configuration names, each listed once.
        """
        return sorted({webhook.get_configuration_name() for webhook in self.webhooks if webhook.get_service_namespace() in namespaces})
