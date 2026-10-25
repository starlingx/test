"""Unit tests for the kube-apiserver keywords: manifest parsing, manifest disabling, the process helpers and whether it is listening on its direct port."""

from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.apiserver.kube_apiserver_keywords import KUBE_APISERVER_DIRECT_PORT, KUBE_APISERVER_DISABLED_MANIFEST_PATH, KUBE_APISERVER_MANIFEST_PATH, KubeApiserverKeywords

FILE_KEYWORDS = "keywords.k8s.apiserver.kube_apiserver_keywords.FileKeywords"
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


def test_etcd_servers_are_split_into_endpoints():
    """--etcd-servers is split on commas and empty entries are dropped."""
    keywords = build_keywords(["    - --etcd-servers=https://192.168.206.1:2379,https://192.168.206.2:2379,\n"])
    assert keywords.get_etcd_servers("controller-0") == ["https://192.168.206.1:2379", "https://192.168.206.2:2379"]


def test_disable_manifest_moves_the_manifest_to_its_disabled_sibling():
    """The manifest is moved with sudo out of the manifests directory, which makes kubelet stop the static pod."""
    keywords = build_keywords([])
    with patch(FILE_KEYWORDS) as file_keywords:
        keywords.disable_manifest()
    file_keywords.return_value.move_file.assert_called_once_with(KUBE_APISERVER_MANIFEST_PATH, KUBE_APISERVER_DISABLED_MANIFEST_PATH, sudo=True)


@pytest.mark.parametrize("return_code, expected", [(0, True), (1, False)])
def test_manifest_is_disabled_when_the_disabled_sibling_exists(return_code, expected):
    """The manifest is reported as disabled for a zero exit code of 'test -e' and as enabled for any other."""
    keywords = build_keywords([])
    keywords.ssh_connection.get_return_code.return_value = return_code
    assert keywords.is_manifest_disabled() is expected
    keywords.ssh_connection.send_as_sudo.assert_called_once_with(f"test -e {KUBE_APISERVER_DISABLED_MANIFEST_PATH}")


def test_restore_manifest_moves_the_manifest_back_when_it_is_disabled():
    """A disabled manifest is moved back into the manifests directory, which makes kubelet start the static pod."""
    keywords = build_keywords([])
    keywords.ssh_connection.get_return_code.return_value = 0
    with patch(FILE_KEYWORDS) as file_keywords:
        keywords.restore_manifest()
    file_keywords.return_value.move_file.assert_called_once_with(KUBE_APISERVER_DISABLED_MANIFEST_PATH, KUBE_APISERVER_MANIFEST_PATH, sudo=True)


def test_restore_manifest_does_nothing_when_nothing_is_disabled():
    """restore_manifest is safe to call twice: with no '.disabled' manifest it does not move anything."""
    keywords = build_keywords([])
    keywords.ssh_connection.get_return_code.return_value = 1
    with patch(FILE_KEYWORDS) as file_keywords:
        keywords.restore_manifest()
    file_keywords.return_value.move_file.assert_not_called()


def test_process_pid_is_the_first_numeric_line():
    """The echoed command and the prompt around the pgrep output are not read as a pid."""
    keywords = build_keywords([])
    keywords.ssh_connection.send_as_sudo.return_value = ["pgrep kube-apiserver || true\n", "452631\n", "sysadmin@controller-1:~$ "]
    assert keywords.get_process_pid() == "452631"
    assert keywords.is_process_running() is True


def test_no_process_gives_an_empty_pid():
    """With no kube-apiserver running, the pid is empty and the process is reported as not running."""
    keywords = build_keywords([])
    keywords.ssh_connection.send_as_sudo.return_value = ["pgrep kube-apiserver || true\n", "sysadmin@controller-1:~$ "]
    assert keywords.get_process_pid() == ""
    assert keywords.is_process_running() is False


def test_kill_matches_the_process_name_with_sigkill():
    """The kill matches the process name, so the command line of the kill command itself is not matched."""
    keywords = build_keywords([])
    keywords.kill_process()
    keywords.ssh_connection.send_as_sudo.assert_called_once_with("pkill -KILL kube-apiserver || true")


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
