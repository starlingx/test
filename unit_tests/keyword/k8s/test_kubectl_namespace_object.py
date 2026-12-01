"""Unit tests for the labels of KubectlNamespaceObject."""

import unittest

from keywords.k8s.namespace.object.kubectl_namespace_label_object import KubectlNamespaceLabelObject
from keywords.k8s.namespace.object.kubectl_namespace_object import KubectlNamespaceObject


class TestKubectlNamespaceObject(unittest.TestCase):
    """get_label searches the namespace's label objects by key."""

    def setUp(self):
        """Build a namespace with two labels."""
        self.namespace = KubectlNamespaceObject("istio-system")
        self.namespace.set_labels(
            [
                KubectlNamespaceLabelObject("pod-security.kubernetes.io/enforce", "privileged"),
                KubectlNamespaceLabelObject("pod-security.kubernetes.io/enforce-version", "latest"),
            ]
        )

    def test_get_label_finds_the_value_by_key(self):
        """The value of a set label is returned."""
        self.assertEqual(self.namespace.get_label("pod-security.kubernetes.io/enforce"), "privileged")
        self.assertEqual(self.namespace.get_label("pod-security.kubernetes.io/enforce-version"), "latest")

    def test_a_missing_label_reads_as_empty(self):
        """A label that is not set reads as an empty string, also on a namespace with no labels."""
        self.assertEqual(self.namespace.get_label("pod-security.kubernetes.io/warn"), "")
        self.assertEqual(KubectlNamespaceObject("default").get_label("pod-security.kubernetes.io/enforce"), "")

    def test_labels_default_to_an_empty_list(self):
        """A new namespace object has no labels."""
        self.assertEqual(KubectlNamespaceObject("default").get_labels(), [])


if __name__ == "__main__":
    unittest.main()
