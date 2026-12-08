"""Unit tests for the DrbdKeywords status parsing, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.linux.drbd.drbd_keywords import DrbdKeywords

DRBD9_CONNECTED = ["drbd-etcd role:Primary", "  disk:UpToDate", "  controller-1 role:Secondary", "    replication:Established peer-disk:UpToDate", "  connection:Connected", "sysadmin@controller-0:~$ "]
DRBD9_PEER_SYNCED_LOCAL_NOT = ["drbd-etcd role:Primary", "  disk:Inconsistent", "  controller-1 role:Secondary", "    peer-disk:UpToDate", "  connection:Connected"]
DRBD9_NO_PEER_REPORTED = ["drbd-etcd role:Primary", "  disk:UpToDate"]
DRBD9_PEER_NOT_CONNECTED = ["drbd-etcd role:Primary", "  disk:UpToDate", "  controller-1 connection:Unconnected"]
DRBD9_PEER_DISCONNECTING = ["drbd-etcd role:Primary", "  disk:UpToDate", "  controller-1 connection:Disconnecting"]
DRBD8_CONNECTED = ["cs:Connected ro:Primary/Secondary ds:UpToDate/UpToDate"]
DRBD9_TWO_PEERS_CONNECTED = ["drbd-etcd role:Primary", "  disk:UpToDate", "  controller-1 connection:Connected", "  controller-2 connection:Connected"]
DRBD9_ONE_PEER_CONNECTED_ONE_NOT = ["drbd-etcd role:Primary", "  disk:UpToDate", "  controller-1 connection:Connected", "  controller-2 connection:StandAlone"]


def build_drbd_keywords(output: list[str], return_code: int = 0) -> DrbdKeywords:
    """Build DrbdKeywords on a mocked SSH connection that returns the given command output.

    Args:
        output (list[str]): the output lines that the mocked SSH connection returns.
        return_code (int): the return code that the mocked SSH connection reports.

    Returns:
        DrbdKeywords: the keywords under test.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send_as_sudo.return_value = output
    ssh_connection.send.return_value = output
    ssh_connection.get_return_code.return_value = return_code
    return DrbdKeywords(ssh_connection)


@patch("keywords.base_keyword.get_logger")
@pytest.mark.parametrize(
    "output, expected_synced, expected_connected",
    [
        (DRBD9_CONNECTED, True, True),
        (DRBD9_PEER_SYNCED_LOCAL_NOT, False, True),
        (DRBD9_NO_PEER_REPORTED, True, True),
        (DRBD9_PEER_NOT_CONNECTED, True, False),
        (DRBD9_PEER_DISCONNECTING, True, False),
        (DRBD8_CONNECTED, True, True),
        (DRBD9_TWO_PEERS_CONNECTED, True, True),
        (DRBD9_ONE_PEER_CONNECTED_ONE_NOT, True, False),
    ],
)
def test_resource_state_is_read_from_the_status_text(mock_logger, output, expected_synced, expected_connected):
    """The local disk and the connection state are read as whole words from the drbdadm status text."""
    drbd_keywords = build_drbd_keywords(output)
    assert drbd_keywords.is_resource_synced("drbd-etcd") is expected_synced
    assert drbd_keywords.is_resource_connected("drbd-etcd") is expected_connected


@patch("keywords.base_keyword.get_logger")
def test_unconnected_state_is_not_a_connection(mock_logger):
    """The word 'unconnected' contains 'connected' but is not a connected state."""
    assert build_drbd_keywords(["  controller-1 connection:Unconnected", "  disk:Diskless"]).is_resource_connected("drbd-etcd") is False


@patch("keywords.base_keyword.get_logger")
def test_failed_drbdadm_command_raises(mock_logger):
    """A non zero return code of drbdadm is reported instead of being parsed as an empty status."""
    with pytest.raises(Exception):
        build_drbd_keywords(["resource not found"], return_code=10).get_resource_status_text("drbd-etcd")


@patch("keywords.base_keyword.get_logger")
def test_failed_df_command_raises(mock_logger):
    """A non zero return code of df is reported instead of being treated as a path that is not on DRBD."""
    with pytest.raises(Exception):
        build_drbd_keywords(["df: no such file"], return_code=1).is_path_on_drbd("/opt/missing")


@patch("keywords.base_keyword.get_logger")
def test_path_on_drbd_matches_the_device_token(mock_logger):
    """A DRBD device token marks the path as DRBD backed, and a path that only contains the word does not."""
    drbd_output = ["Filesystem 1K-blocks Used Available Use% Mounted on", "/dev/drbd0 1000 10 990 1% /opt/etcd"]
    local_output = ["Filesystem 1K-blocks Used Available Use% Mounted on", "/dev/sda1 1000 10 990 1% /opt/drbd-notes"]
    assert build_drbd_keywords(drbd_output).is_path_on_drbd("/opt/etcd") is True
    assert build_drbd_keywords(local_output).is_path_on_drbd("/opt/drbd-notes") is False
