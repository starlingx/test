"""Unit tests for PodSecurityViolationObject."""

import unittest

from keywords.k8s.namespace.object.pod_security_violation_object import PodSecurityViolationObject


class TestPodSecurityViolationObject(unittest.TestCase):
    """A violation carries the pod name and the reasons."""

    def test_getters(self):
        """Both fields are returned as given."""
        violation = PodSecurityViolationObject("istio-cni-node-abcde", "hostPath volumes")
        self.assertEqual(violation.get_pod_name(), "istio-cni-node-abcde")
        self.assertEqual(violation.get_reasons(), "hostPath volumes")


if __name__ == "__main__":
    unittest.main()
