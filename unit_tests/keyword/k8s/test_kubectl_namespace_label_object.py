"""Unit tests for KubectlNamespaceLabelObject."""

import unittest

from keywords.k8s.namespace.object.kubectl_namespace_label_object import KubectlNamespaceLabelObject


class TestKubectlNamespaceLabelObject(unittest.TestCase):
    """A namespace label carries its key and value."""

    def test_getters(self):
        """Both fields are returned as given."""
        label = KubectlNamespaceLabelObject("pod-security.kubernetes.io/enforce", "privileged")
        self.assertEqual(label.get_key(), "pod-security.kubernetes.io/enforce")
        self.assertEqual(label.get_value(), "privileged")


if __name__ == "__main__":
    unittest.main()
