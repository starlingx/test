"""Unit tests for the deployment patch keywords, run against a mocked SSH connection."""

import json
import shlex
from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.deployments.kubectl_patch_deployments_keywords import KubectlPatchDeploymentsKeywords


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.base_keyword.get_logger"):
        yield


def build_keywords() -> tuple[KubectlPatchDeploymentsKeywords, NonCallableMagicMock]:
    """Build the keywords on a mocked SSH connection.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Returns:
        tuple[KubectlPatchDeploymentsKeywords, NonCallableMagicMock]: the keywords and the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.get_return_code.return_value = 0
    return KubectlPatchDeploymentsKeywords(ssh_connection, kubeconfig_path="/etc/kubernetes/admin.conf"), ssh_connection


def get_kubectl_words(ssh_connection: NonCallableMagicMock) -> list[str]:
    """Split the kubectl command that was sent into shell words, without the KUBECONFIG export prefix.

    Args:
        ssh_connection (NonCallableMagicMock): the mocked connection that received the command.

    Returns:
        list[str]: the words of the kubectl command.
    """
    command = ssh_connection.send.call_args.args[0]
    return shlex.split(command.split(";", 1)[1])


def test_patch_sets_replicas_and_spread_constraint_in_one_command():
    """The replica count and the host spread constraint are sent by the same kubectl patch."""
    keywords, ssh_connection = build_keywords()

    keywords.spread_replicas_across_hosts("ha-workload", 3, namespace="test")

    words = get_kubectl_words(ssh_connection)
    assert words[:4] == ["kubectl", "patch", "deployment", "ha-workload"]
    assert words[-2:] == ["-n", "test"]
    patch_document = json.loads(words[words.index("-p") + 1])
    assert patch_document["spec"]["replicas"] == 3
    constraint = patch_document["spec"]["template"]["spec"]["topologySpreadConstraints"][0]
    assert constraint["topologyKey"] == "kubernetes.io/hostname"
    assert constraint["whenUnsatisfiable"] == "DoNotSchedule"
    assert constraint["labelSelector"]["matchLabels"] == {"app": "ha-workload"}


def test_deployment_name_is_quoted():
    """A deployment name is quoted, so it cannot add shell syntax to the command."""
    keywords, ssh_connection = build_keywords()

    keywords.spread_replicas_across_hosts("name; reboot", 2)

    assert get_kubectl_words(ssh_connection)[3] == "name; reboot"
