"""Unit tests for SsKeywords.get_listening_sockets, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

from framework.ssh.ssh_connection import SSHConnection
from keywords.linux.ss.ss_keywords import SsKeywords

SS_OUTPUT = [
    "State  Recv-Q Send-Q Local Address:Port  Peer Address:Port Process\n",
    'LISTEN 0      4096   192.168.206.1:6443        0.0.0.0:*     users:(("haproxy",pid=1234,fd=7))\n',
    'LISTEN 0      4096   [fd00:0:0:0::2]:16443        [::]:*     users:(("kube-apiserver",pid=99,fd=3))\n',
    "LISTEN 0      128          0.0.0.0:22           0.0.0.0:*\n",
    "ESTAB  0      0      192.168.206.1:6443  192.168.206.3:5000\n",
    "sysadmin@controller-0:~$ ",
]


def build_mock_ssh_connection() -> NonCallableMagicMock:
    """Build a non-callable mocked SSH connection that returns the sample 'ss -tlnp' output.

    Returns:
        NonCallableMagicMock: the mocked SSH connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send_as_sudo.return_value = SS_OUTPUT
    ssh_connection.get_return_code.return_value = 0
    return ssh_connection


@patch("keywords.linux.ss.ss_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_only_listening_sockets_are_returned(mock_base_logger, mock_logger):
    """The header, established connections and the prompt are skipped."""
    sockets = SsKeywords(build_mock_ssh_connection()).get_listening_sockets("controller-0")
    assert [(listening_socket.get_address(), listening_socket.get_port()) for listening_socket in sockets] == [("192.168.206.1", 6443), ("fd00::2", 16443), ("0.0.0.0", 22)]


@patch("keywords.linux.ss.ss_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_ipv6_addresses_are_unbracketed_and_normalized(mock_base_logger, mock_logger):
    """An IPv6 local address loses its brackets and is converted to its canonical form."""
    sockets = SsKeywords(build_mock_ssh_connection()).get_listening_sockets("controller-0")
    assert sockets[1].get_address() == "fd00::2"


@patch("keywords.linux.ss.ss_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_owning_process_is_read_and_empty_when_missing(mock_base_logger, mock_logger):
    """The owning process comes from the users column, and is empty when ss does not report one."""
    sockets = SsKeywords(build_mock_ssh_connection()).get_listening_sockets("controller-0")
    assert [listening_socket.get_process_name() for listening_socket in sockets] == ["haproxy", "kube-apiserver", ""]
