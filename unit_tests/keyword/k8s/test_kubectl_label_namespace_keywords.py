"""Unit tests for the namespace label keyword.

Cover the command the keyword builds and the fact that it asserts the write's own return code. The
assertion is the point of the keyword: a label that silently failed to apply produces a failure much
further away from its cause, in whatever depended on the label being set.
"""

import unittest
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from keywords.k8s.namespace.kubectl_label_namespace_keywords import KubectlLabelNamespaceKeywords


class TestKubectlLabelNamespaceKeywords(unittest.TestCase):
    """Test suite for KubectlLabelNamespaceKeywords."""

    NAMESPACE = "stxtest-istio-pre"

    def setUp(self):
        """Silence the BaseKeyword logging wrapper and the keyword's own logger."""
        self.patchers = [
            patch("keywords.base_keyword.get_logger"),
            patch("keywords.k8s.namespace.kubectl_label_namespace_keywords.get_logger"),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.addCleanup(self._stop_patchers)

    def _stop_patchers(self):
        """Stop the logger patchers."""
        for patcher in self.patchers:
            patcher.stop()

    def _build_keywords(self, return_code: int = 0) -> KubectlLabelNamespaceKeywords:
        """Return a keyword instance whose SSH connection reports the given return code.

        BaseKeyword.__getattribute__ wraps every callable attribute in a logging wrapper, so
        collaborators are installed with object.__setattr__ and built from NonCallableMagicMock to
        keep that wrapper from replacing them.

        Args:
            return_code (int): the return code the fake SSH connection reports. Defaults to 0.

        Returns:
            KubectlLabelNamespaceKeywords: instance with a stubbed SSH connection.
        """
        keywords = KubectlLabelNamespaceKeywords.__new__(KubectlLabelNamespaceKeywords)
        ssh = NonCallableMagicMock()
        ssh.send = MagicMock(return_value=[""])
        ssh.get_return_code = MagicMock(return_value=return_code)
        k8s_config = NonCallableMagicMock()
        k8s_config.export = MagicMock(side_effect=lambda command: command)
        object.__setattr__(keywords, "ssh_connection", ssh)
        object.__setattr__(keywords, "k8s_config", k8s_config)
        return keywords

    def test_label_namespace_sends_the_expected_command(self):
        """The label write targets a namespace and overwrites an existing value."""
        keywords = self._build_keywords()
        keywords.label_namespace(self.NAMESPACE, "istio-injection", "enabled")
        keywords.ssh_connection.send.assert_called_once_with(f"kubectl label namespace {self.NAMESPACE} istio-injection=enabled --overwrite")

    def test_label_namespace_asserts_the_return_code(self):
        """A non-zero return code from the label write fails rather than being ignored."""
        keywords = self._build_keywords(return_code=1)
        with self.assertRaises(AssertionError) as raised:
            keywords.label_namespace(self.NAMESPACE, "istio-injection", "enabled")
        self.assertIn("Return code was 1", str(raised.exception))

    def test_remove_label_sends_the_expected_command(self):
        """Removing a label uses the trailing-dash form and names no value."""
        keywords = self._build_keywords()
        keywords.remove_label(self.NAMESPACE, "istio-injection")
        keywords.ssh_connection.send.assert_called_once_with(f"kubectl label namespace {self.NAMESPACE} istio-injection-")

    def test_remove_label_asserts_the_return_code(self):
        """A non-zero return code from the label removal fails rather than being ignored."""
        keywords = self._build_keywords(return_code=1)
        with self.assertRaises(AssertionError) as raised:
            keywords.remove_label(self.NAMESPACE, "istio-injection")
        self.assertIn("Return code was 1", str(raised.exception))

    def test_it_labels_a_namespace_and_not_a_node(self):
        """Guard against the keyword being copied from the node equivalent without editing the verb.

        The node keyword it is modelled on is otherwise identical, and 'kubectl label node' against a
        namespace name fails on the lab rather than at review time.
        """
        keywords = self._build_keywords()
        keywords.label_namespace(self.NAMESPACE, "istio-injection", "enabled")
        sent = keywords.ssh_connection.send.call_args[0][0]
        self.assertIn("label namespace", sent)
        self.assertNotIn("label node", sent)

    def test_dry_run_label_sends_a_server_side_dry_run(self):
        """The dry run asks the API server and never writes the label."""
        keywords = self._build_keywords()
        keywords.dry_run_label_namespace("istio-system", "pod-security.kubernetes.io/enforce", "baseline")
        keywords.ssh_connection.send.assert_called_once_with("kubectl label namespace istio-system pod-security.kubernetes.io/enforce=baseline --overwrite --dry-run=server")

    def test_dry_run_label_returns_the_violating_pods(self):
        """Each pod the API server warns about comes back as a violation object, with the level."""
        keywords = self._build_keywords()
        keywords.ssh_connection.send = MagicMock(
            return_value=[
                'Warning: existing pods in namespace "istio-system" violate the new PodSecurity enforce level "baseline:latest"',
                "Warning: istio-cni-node-abcde: non-default capabilities, hostPath volumes",
                "Warning: istiod-7c9d4-xk2lp: seccompProfile",
                "namespace/istio-system labeled (server dry run)",
            ]
        )
        output = keywords.dry_run_label_namespace("istio-system", "pod-security.kubernetes.io/enforce", "baseline")
        self.assertEqual(output.get_level(), "baseline:latest")
        self.assertEqual([violation.get_pod_name() for violation in output.get_violations()], ["istio-cni-node-abcde", "istiod-7c9d4-xk2lp"])
        self.assertEqual(output.get_violations()[0].get_reasons(), "non-default capabilities, hostPath volumes")
        self.assertTrue(output.has_violation_for_pod_prefix("istio-cni-node"))
        self.assertEqual(len(output.get_violations_for_pod_prefix("istiod")), 1)
        self.assertFalse(output.has_violation_for_pod_prefix("kiali"))

    def test_dry_run_label_without_warnings_has_no_violations(self):
        """A level every pod satisfies reports no violation."""
        keywords = self._build_keywords()
        keywords.ssh_connection.send = MagicMock(return_value=["namespace/istio-system labeled (server dry run)"])
        output = keywords.dry_run_label_namespace("istio-system", "pod-security.kubernetes.io/enforce", "privileged")
        self.assertEqual(output.get_violations(), [])
        self.assertEqual(output.get_level(), "")
        self.assertFalse(output.has_violation_for_pod_prefix("istio-cni-node"))

    def test_dry_run_label_asserts_the_return_code(self):
        """A rejected dry run fails rather than returning text that looks like an answer."""
        keywords = self._build_keywords(return_code=1)
        with self.assertRaises(AssertionError) as raised:
            keywords.dry_run_label_namespace("istio-system", "pod-security.kubernetes.io/enforce", "baseline")
        self.assertIn("Return code was 1", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
