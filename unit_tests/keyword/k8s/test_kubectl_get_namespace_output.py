"""Unit tests for KubectlGetNamespaceOutput."""

import json
import unittest

from keywords.k8s.namespace.object.kubectl_get_namespace_output import KubectlGetNamespaceOutput

NAMESPACE_JSON = {
    "apiVersion": "v1",
    "kind": "Namespace",
    "metadata": {
        "name": "istio-system",
        "labels": {
            "kubernetes.io/metadata.name": "istio-system",
            "pod-security.kubernetes.io/enforce": "privileged",
            "pod-security.kubernetes.io/enforce-version": "latest",
        },
    },
    "status": {"phase": "Active"},
}


class TestKubectlGetNamespaceOutput(unittest.TestCase):
    """The JSON of one namespace becomes a namespace object with a list of label objects."""

    def test_labels_and_status_are_parsed(self):
        """The name, the phase and every label are readable; each label is a key/value object."""
        namespace = KubectlGetNamespaceOutput(json.dumps(NAMESPACE_JSON, indent=2).splitlines()).get_namespace()
        self.assertEqual(namespace.get_name(), "istio-system")
        self.assertEqual(namespace.get_status(), "Active")
        labels = namespace.get_labels()
        self.assertEqual(len(labels), 3)
        self.assertEqual(
            [(label.get_key(), label.get_value()) for label in labels],
            [
                ("kubernetes.io/metadata.name", "istio-system"),
                ("pod-security.kubernetes.io/enforce", "privileged"),
                ("pod-security.kubernetes.io/enforce-version", "latest"),
            ],
        )

    def test_a_namespace_without_labels_has_an_empty_list(self):
        """A namespace with no labels in its metadata gets an empty label list."""
        without = dict(NAMESPACE_JSON, metadata={"name": "default"})
        namespace = KubectlGetNamespaceOutput(json.dumps(without)).get_namespace()
        self.assertEqual(namespace.get_labels(), [])


if __name__ == "__main__":
    unittest.main()
