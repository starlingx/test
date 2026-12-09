"""Unit tests for the keywords that control the fixed etcd member of a controller."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.etcd.etcd_fixed_member_keywords import EtcdFixedMemberKeywords


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger"), patch("keywords.base_keyword.get_logger"):
        yield


def build_mock_ssh_connection(output: list[str], return_code: int = 0) -> NonCallableMagicMock:
    """Build a non-callable mocked SSH connection that returns the given output.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Args:
        output (list[str]): the output lines that the mocked SSH connection returns.
        return_code (int): the return code that the mocked SSH connection reports.

    Returns:
        NonCallableMagicMock: the mocked SSH connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    ssh_connection.send_as_sudo.return_value = output
    ssh_connection.get_return_code.return_value = return_code
    ssh_connection.get_name.return_value = "controller-1"
    return ssh_connection


def test_stop_asks_pmond_and_systemd_to_stop_the_member():
    """The member is stopped through pmond first, then through systemd, on the given connection."""
    host_ssh = build_mock_ssh_connection([])
    EtcdFixedMemberKeywords(host_ssh).stop_fixed_member()
    assert [call.args[0] for call in host_ssh.send_as_sudo.call_args_list] == ["/usr/local/sbin/pmon-stop etcd-fixed", "systemctl stop etcd-fixed.service"]


def test_start_asks_pmond_to_start_the_member():
    """The member is started through pmond, which also resumes monitoring it, on the given connection."""
    host_ssh = build_mock_ssh_connection([])
    EtcdFixedMemberKeywords(host_ssh).start_fixed_member()
    host_ssh.send_as_sudo.assert_called_once_with("/usr/local/sbin/pmon-start etcd-fixed")


def test_main_pid_is_read_from_systemctl():
    """The main process id is the MainPID property of etcd-fixed.service."""
    host_ssh = build_mock_ssh_connection(["MainPID=264038\n"])
    assert EtcdFixedMemberKeywords(host_ssh).get_fixed_member_pid() == "264038"
    host_ssh.send.assert_called_once_with("systemctl show etcd-fixed.service --property=MainPID")


def test_main_pid_is_zero_when_the_member_is_not_running():
    """systemd reports a main process id of 0 for a stopped service, which is returned as it is."""
    host_ssh = build_mock_ssh_connection(["MainPID=0\n"])
    assert EtcdFixedMemberKeywords(host_ssh).get_fixed_member_pid() == "0"


def test_missing_pid_is_reported():
    """An output without a numeric process id raises instead of returning it."""
    host_ssh = build_mock_ssh_connection(["MainPID=\n"])
    with pytest.raises(KeywordException):
        EtcdFixedMemberKeywords(host_ssh).get_fixed_member_pid()


def test_kill_signals_only_the_fixed_service():
    """Only the main process of etcd-fixed.service is killed, so the floating etcd member is untouched."""
    host_ssh = build_mock_ssh_connection([])
    EtcdFixedMemberKeywords(host_ssh).kill_fixed_member()
    host_ssh.send_as_sudo.assert_called_once_with("systemctl kill --kill-whom=main --signal=SIGKILL etcd-fixed.service")


def test_a_failed_command_fails_the_keyword():
    """A non zero return code fails the keyword."""
    host_ssh = build_mock_ssh_connection([], return_code=1)
    with pytest.raises(Exception):
        EtcdFixedMemberKeywords(host_ssh).start_fixed_member()


@patch("keywords.cloud_platform.ssh.lab_connection_keywords.LabConnectionKeywords.get_ssh_for_hostname")
def test_every_command_runs_on_the_given_connection(mock_get_ssh_for_hostname):
    """The keywords never open a connection of their own, so a polling loop reuses the connection of the test."""
    host_ssh = build_mock_ssh_connection(["MainPID=264038\n"])
    keywords = EtcdFixedMemberKeywords(host_ssh)
    keywords.stop_fixed_member()
    keywords.start_fixed_member()
    for _ in range(24):
        keywords.get_fixed_member_pid()
    keywords.kill_fixed_member()
    mock_get_ssh_for_hostname.assert_not_called()
    assert host_ssh.send.call_count == 24 and host_ssh.send_as_sudo.call_count == 4


@pytest.mark.parametrize("connection_name", ["controller-1", "controller-1_1796828986.864147", "controller-1_1796828986"])
def test_log_messages_name_the_controller_without_the_connection_suffix(connection_name):
    """The timestamp that SSHConnectionManager appends to a reused connection name is left out of the log messages."""
    host_ssh = build_mock_ssh_connection([])
    host_ssh.get_name.return_value = connection_name
    with patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger") as mock_logger:
        EtcdFixedMemberKeywords(host_ssh).start_fixed_member()
    mock_logger.return_value.log_info.assert_called_once_with("Starting etcd-fixed on controller-1 through pmond")
