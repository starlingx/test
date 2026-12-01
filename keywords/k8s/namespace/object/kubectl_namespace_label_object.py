"""One label of a Kubernetes namespace."""


class KubectlNamespaceLabelObject:
    """Class to hold one label of a Kubernetes namespace."""

    def __init__(self, key: str, value: str):
        """
        Constructor.

        Args:
            key (str): the full label key, for example "pod-security.kubernetes.io/enforce".
            value (str): the label value.
        """
        self.key = key
        self.value = value

    def get_key(self) -> str:
        """
        Getter for the label key.

        Returns:
            str: the full label key.
        """
        return self.key

    def get_value(self) -> str:
        """
        Getter for the label value.

        Returns:
            str: the label value.
        """
        return self.value
