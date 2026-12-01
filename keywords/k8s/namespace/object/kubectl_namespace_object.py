from typing import List

from keywords.k8s.namespace.object.kubectl_namespace_label_object import KubectlNamespaceLabelObject


class KubectlNamespaceObject:
    """Class to hold attributes of a 'kubectl get ns' namespace entry."""

    def __init__(self, name: str):
        """
        Constructor.

        Args:
            name (str): Name of the namespace.
        """
        self.name = name
        self.status = None
        self.age = None
        self.labels: List[KubectlNamespaceLabelObject] = []

    def get_name(self) -> str:
        """
        Getter for the NAME entry.

        Returns:
            str: The name of the namespace.
        """
        return self.name

    def set_status(self, status: str) -> None:
        """
        Setter for the STATUS entry.

        Args:
            status (str): The namespace status.
        """
        self.status = status

    def get_status(self) -> str:
        """
        Getter for the STATUS entry.

        Returns:
            str: The namespace status.
        """
        return self.status

    def set_age(self, age: str) -> None:
        """
        Setter for the AGE entry.

        Args:
            age (str): The namespace age.
        """
        self.age = age

    def get_age(self) -> str:
        """
        Getter for the AGE entry.

        Returns:
            str: The namespace age.
        """
        return self.age

    def set_labels(self, labels: List[KubectlNamespaceLabelObject]) -> None:
        """
        Setter for the namespace labels.

        Args:
            labels (List[KubectlNamespaceLabelObject]): the labels of the namespace.
        """
        self.labels = labels

    def get_labels(self) -> List[KubectlNamespaceLabelObject]:
        """
        Getter for the namespace labels.

        Returns:
            List[KubectlNamespaceLabelObject]: the labels; empty when the namespace has no labels or they were not read.
        """
        return self.labels

    def get_label(self, key: str) -> str:
        """
        Getter for the value of one namespace label.

        Args:
            key (str): the full label key, for example "pod-security.kubernetes.io/enforce".

        Returns:
            str: the label value, or an empty string when the label is not set.
        """
        for label in self.labels:
            if label.get_key() == key:
                return label.get_value()
        return ""
