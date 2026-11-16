"""Unit tests for KubectlGetNamespacesKeywords.get_namespace."""

import json
import unittest
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords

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


class TestKubectlGetNamespacesKeywords(unittest.TestCase):
    """get_namespace reads the namespace in one JSON call and checks the return code."""

    def setUp(self):
        """Silence the keyword logger."""
        patcher = patch("keywords.base_keyword.get_logger")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _build_keywords(self, return_code: int = 0) -> KubectlGetNamespacesKeywords:
        """Return a keyword instance whose SSH connection reports the given return code.

        Args:
            return_code (int): the return code the fake SSH connection reports. Defaults to 0.

        Returns:
            KubectlGetNamespacesKeywords: instance with a stubbed SSH connection.
        """
        keywords = KubectlGetNamespacesKeywords.__new__(KubectlGetNamespacesKeywords)
        ssh = NonCallableMagicMock()
        ssh.send = MagicMock(return_value=json.dumps(NAMESPACE_JSON).splitlines())
        ssh.get_return_code = MagicMock(return_value=return_code)
        k8s_config = NonCallableMagicMock()
        k8s_config.export = MagicMock(side_effect=lambda command: command)
        object.__setattr__(keywords, "ssh_connection", ssh)
        object.__setattr__(keywords, "k8s_config", k8s_config)
        return keywords

    def test_one_json_call(self):
        """The namespace and all its labels come from a single 'kubectl get namespace -o json'."""
        keywords = self._build_keywords()
        namespace = keywords.get_namespace("istio-system").get_namespace()
        keywords.ssh_connection.send.assert_called_once_with("kubectl get namespace istio-system -o json")
        self.assertEqual(namespace.get_label("pod-security.kubernetes.io/enforce"), "privileged")

    def test_a_failed_read_fails(self):
        """A non-zero return code fails rather than returning a parsed namespace."""
        keywords = self._build_keywords(return_code=1)
        with self.assertRaises(AssertionError) as raised:
            keywords.get_namespace("istio-system")
        self.assertIn("Return code was 1", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
