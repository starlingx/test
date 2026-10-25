"""Unit tests for the kube-apiserver keywords: whether it is listening on its direct port."""

from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.apiserver.kube_apiserver_keywords import KUBE_APISERVER_DIRECT_PORT, KubeApiserverKeywords

SS_KEYWORDS = "keywords.k8s.apiserver.kube_apiserver_keywords.SsKeywords"


def build_keywords() -> KubeApiserverKeywords:
    """Build the keywords on a mocked SSH connection.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Returns:
        KubeApiserverKeywords: keywords built on the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    return KubeApiserverKeywords(ssh_connection)


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.base_keyword.get_logger"):
        yield


def build_listening_socket(port: int) -> MagicMock:
    """Build a mocked listening socket that reports the given port.

    Args:
        port (int): the port the mocked socket reports.

    Returns:
        MagicMock: the mocked socket.
    """
    listening_socket = MagicMock()
    listening_socket.get_port.return_value = port
    return listening_socket


def test_is_listening_true_when_the_direct_port_is_among_the_sockets():
    """The host is reported as listening when one of its sockets is on the kube-apiserver direct port."""
    keywords = build_keywords()
    with patch(SS_KEYWORDS) as ss_keywords:
        ss_keywords.return_value.get_listening_sockets.return_value = [build_listening_socket(22), build_listening_socket(KUBE_APISERVER_DIRECT_PORT)]
        assert keywords.is_listening("controller-0") is True


def test_is_listening_false_when_the_direct_port_is_not_among_the_sockets():
    """The host is reported as not listening when none of its sockets is on the kube-apiserver direct port."""
    keywords = build_keywords()
    with patch(SS_KEYWORDS) as ss_keywords:
        ss_keywords.return_value.get_listening_sockets.return_value = [build_listening_socket(22)]
        assert keywords.is_listening("controller-0") is False
