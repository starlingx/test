"""Unit tests for the Kubernetes API readiness probe."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.api_health.kube_api_health_keywords import KubeApiHealthKeywords

KUBECONFIG_PATH = "/etc/kubernetes/admin.conf"


def build_keywords(return_code: int = None, send_exception: KeywordException = None) -> KubeApiHealthKeywords:
    """Build the keywords on a mocked SSH connection that answers the /readyz probe.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Args:
        return_code (int): the exit status `send` leaves on the connection, or None if send raises.
        send_exception (KeywordException): exception for `send` to raise, or None to succeed.

    Returns:
        KubeApiHealthKeywords: keywords built on the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    if send_exception is not None:
        ssh_connection.send.side_effect = send_exception
    ssh_connection.get_return_code.return_value = return_code
    return KubeApiHealthKeywords(ssh_connection, kubeconfig_path=KUBECONFIG_PATH)


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.k8s.api_health.kube_api_health_keywords.get_logger"), patch("keywords.base_keyword.get_logger"):
        yield


def test_api_functional_when_readyz_exits_zero():
    """A zero exit status from the /readyz probe is reported as functional."""
    assert build_keywords(return_code=0).is_api_functional() is True


def test_api_not_functional_when_readyz_exits_nonzero():
    """A non-zero exit status is reported as not functional, even if the probe still printed output."""
    assert build_keywords(return_code=1).is_api_functional() is False


def test_api_not_functional_when_send_raises():
    """A connection-level failure to even run the probe is reported as not functional, not propagated."""
    assert build_keywords(send_exception=KeywordException("ssh failed")).is_api_functional() is False
