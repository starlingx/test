"""Unit tests for the deployment get keywords, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.deployments.kubectl_get_deployments_keywords import KubectlGetDeploymentsKeywords

DEPLOYMENTS_OUTPUT = [
    "NAME               READY   UP-TO-DATE   AVAILABLE   AGE\n",
    "ha-workload-test   4/4     4            4           2m\n",
    "other-workload     1/1     1            1           9d\n",
]


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
        yield


def build_keywords() -> KubectlGetDeploymentsKeywords:
    """Build the keywords on a mocked SSH connection that lists two deployments.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Returns:
        KubectlGetDeploymentsKeywords: the keywords under test.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = DEPLOYMENTS_OUTPUT
    ssh_connection.get_return_code.return_value = 0
    return KubectlGetDeploymentsKeywords(ssh_connection, kubeconfig_path="/etc/kubernetes/admin.conf")


def test_existing_deployment_is_accepted():
    """A deployment that is listed by kubectl passes the validation."""
    build_keywords().validate_deployment_exists("ha-workload-test")


def test_missing_deployment_fails_the_validation():
    """A deployment that is not listed fails the validation, and a name that is only a prefix of a listed one does not match."""
    with pytest.raises(Exception, match="Validation Failed"):
        build_keywords().validate_deployment_exists("ha-workload")
