"""Unit tests for the kube-apiserver keywords: manifest parsing and whether it is listening on its direct port."""

from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.apiserver.kube_apiserver_keywords import KUBE_APISERVER_DIRECT_PORT, KubeApiserverKeywords

SS_KEYWORDS = "keywords.k8s.apiserver.kube_apiserver_keywords.SsKeywords"

MANIFEST = [
    "spec:\n",
    "  containers:\n",
    "  - command:\n",
    "    - kube-apiserver\n",
    "    # - --bind-address=10.9.9.9\n",
    "    - --advertise-address=192.168.206.2\n",
    "    - --etcd-servers=https://192.168.206.1:2379\n",
    '    - "--bind-address=FD01:0:0:0:0:0:0:2"\n',
    "    - --audit-log-path=/var/log/--bind-address=10.8.8.8\n",
]


def build_keywords(manifest: list[str] = ()) -> KubeApiserverKeywords:
    """Build the keywords on a mocked SSH connection that reads the given manifest.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Args:
        manifest (list[str]): the lines of the manifest that the mocked connection returns, for the tests that read it.

    Returns:
        KubeApiserverKeywords: keywords built on the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send_as_sudo.return_value = list(manifest)
    return KubeApiserverKeywords(ssh_connection)


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.k8s.apiserver.kube_apiserver_keywords.get_logger"), patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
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


def test_bind_address_ignores_comments_and_unrelated_arguments():
    """Only the line that is the flag itself is read, and the address is normalized."""
    assert build_keywords(MANIFEST).get_bind_address("controller-0") == "fd01::2"


def test_advertise_address_is_read_on_its_own():
    """The advertise address is its own lookup, so the caller knows which flag the address came from."""
    assert build_keywords(MANIFEST).get_advertise_address("controller-0") == "192.168.206.2"


def test_missing_flag_returns_none():
    """A manifest that does not declare the flag gives None."""
    assert build_keywords(["    - --etcd-servers=https://192.168.206.1:2379\n"]).get_bind_address("controller-0") is None


def test_duplicated_flag_fails():
    """A flag declared twice is an error."""
    with pytest.raises(Exception):
        build_keywords(["    - --bind-address=10.0.0.1\n", "    - --bind-address=10.0.0.2\n"]).get_bind_address("controller-0")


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
