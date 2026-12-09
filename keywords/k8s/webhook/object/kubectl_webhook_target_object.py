class KubectlWebhookTargetObject:
    """A mutating admission webhook and the in-cluster service it calls."""

    def __init__(self, configuration_name: str, webhook_name: str, service_namespace: str, service_name: str):
        """Initialize the webhook target.

        Args:
            configuration_name (str): Name of the MutatingWebhookConfiguration that holds the webhook.
            webhook_name (str): Name of the webhook inside the configuration.
            service_namespace (str): Namespace of the service the webhook calls; empty if it calls a URL.
            service_name (str): Name of the service the webhook calls; empty if it calls a URL.
        """
        self.configuration_name = configuration_name
        self.webhook_name = webhook_name
        self.service_namespace = service_namespace
        self.service_name = service_name

    def get_configuration_name(self) -> str:
        """Get the name of the webhook configuration.

        Returns:
            str: The MutatingWebhookConfiguration name.
        """
        return self.configuration_name

    def get_webhook_name(self) -> str:
        """Get the name of the webhook.

        Returns:
            str: The webhook name.
        """
        return self.webhook_name

    def get_service_namespace(self) -> str:
        """Get the namespace of the service the webhook calls.

        Returns:
            str: The namespace, or an empty string if the webhook calls a URL.
        """
        return self.service_namespace

    def get_service_name(self) -> str:
        """Get the name of the service the webhook calls.

        Returns:
            str: The service name, or an empty string if the webhook calls a URL.
        """
        return self.service_name
