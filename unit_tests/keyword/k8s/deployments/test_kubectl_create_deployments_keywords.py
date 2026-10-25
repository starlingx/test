"""Unit tests for the deployment create keyword, run against a mocked SSH connection."""

import shlex
from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.deployments.kubectl_create_deployments_keywords import KubectlCreateDeploymentsKeywords


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.base_keyword.get_logger"):
        yield


def build_keywords() -> tuple[KubectlCreateDeploymentsKeywords, NonCallableMagicMock]:
    """Build the keywords on a mocked SSH connection.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Returns:
        tuple[KubectlCreateDeploymentsKeywords, NonCallableMagicMock]: the keywords and the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.get_return_code.return_value = 0
    return KubectlCreateDeploymentsKeywords(ssh_connection, kubeconfig_path="/etc/kubernetes/admin.conf"), ssh_connection


def get_kubectl_words(ssh_connection: NonCallableMagicMock) -> list[str]:
    """Split the kubectl command that was sent into shell words, without the KUBECONFIG export prefix.

    Args:
        ssh_connection (NonCallableMagicMock): the mocked connection that received the command.

    Returns:
        list[str]: the words of the kubectl command.
    """
    command = ssh_connection.send.call_args.args[0]
    return shlex.split(command.split(";", 1)[1])


def test_create_deployment_sends_name_and_image():
    """The deployment name and image are quoted and sent, with no replicas or namespace flag by default."""
    keywords, ssh_connection = build_keywords()
    keywords.create_deployment("ha-workload-test", "registry.local/pause:3.10.1")
    words = get_kubectl_words(ssh_connection)
    assert words == ["kubectl", "create", "deployment", "ha-workload-test", "--image=registry.local/pause:3.10.1"]


def test_create_deployment_with_replicas_and_namespace():
    """The replicas and namespace flags are included only when given."""
    keywords, ssh_connection = build_keywords()
    keywords.create_deployment("ha-workload-test", "registry.local/pause:3.10.1", replicas=0, namespace="default")
    words = get_kubectl_words(ssh_connection)
    assert words == ["kubectl", "create", "deployment", "ha-workload-test", "--image=registry.local/pause:3.10.1", "--replicas=0", "-n", "default"]


def test_create_deployment_validates_the_return_code():
    """A failed kubectl command fails the keyword."""
    keywords, ssh_connection = build_keywords()
    ssh_connection.get_return_code.return_value = 1
    with pytest.raises(AssertionError):
        keywords.create_deployment("ha-workload-test", "registry.local/pause:3.10.1")
