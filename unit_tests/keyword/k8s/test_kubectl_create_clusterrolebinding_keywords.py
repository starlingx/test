"""Unit tests for KubectlCreateClusterRoleBindingKeywords.clusterrolebinding_exists (exact name match)."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.clusterrolebinding.kubectl_create_clusterrolebinding_keywords import KubectlCreateClusterRoleBindingKeywords

NAME = "kubevirt-admin-binding"


@pytest.mark.parametrize(
    "output, expected",
    [
        (NAME, True),
        ([f"{NAME}\n"], True),
        ("", False),
        (f"{NAME}-2", False),
        ([f"kubectl get clusterrolebinding {NAME} -o jsonpath='{{.metadata.name}}' --ignore-not-found\n", f"{NAME}\n"], True),
        ([f"kubectl get clusterrolebinding {NAME} -o jsonpath='{{.metadata.name}}' --ignore-not-found\n"], False),
    ],
)
@patch("keywords.base_keyword.get_logger")
def test_clusterrolebinding_exists(mock_get_logger, output, expected: bool) -> None:
    """Only an output line equal to the binding name counts as existing."""
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    ssh_connection.get_return_code.return_value = 0
    keywords = KubectlCreateClusterRoleBindingKeywords(ssh_connection, kubeconfig_path="/tmp/fake-kubeconfig")

    assert keywords.clusterrolebinding_exists(NAME) is expected
