class KubectlWebhookConfigurationObject:
    """One validating or mutating webhook configuration from 'kubectl get ... -o json'."""

    def __init__(self, name: str, kind: str, webhook_names: list[str]):
        """Constructor.

        Args:
            name (str): Configuration name.
            kind (str): 'ValidatingWebhookConfiguration' or 'MutatingWebhookConfiguration'.
            webhook_names (list[str]): Names of the webhook entries in the configuration.
        """
        self._name = name
        self._kind = kind
        self._webhook_names = list(webhook_names)

    def get_name(self) -> str:
        """Get the configuration name.

        Returns:
            str: The configuration name.
        """
        return self._name

    def get_kind(self) -> str:
        """Get the configuration kind.

        Returns:
            str: 'ValidatingWebhookConfiguration' or 'MutatingWebhookConfiguration'.
        """
        return self._kind

    def get_webhook_names(self) -> list[str]:
        """Get the names of the webhook entries.

        Returns:
            list[str]: The webhook entry names.
        """
        return list(self._webhook_names)

    def get_webhook_count(self) -> int:
        """Get the number of webhook entries.

        Returns:
            int: The number of entries.
        """
        return len(self._webhook_names)
