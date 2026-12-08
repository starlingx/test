"""Unit tests for FileKeywords.path_exists, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.files.file_keywords import FileKeywords


def build_file_keywords(output: str | list[str]) -> FileKeywords:
    """Build FileKeywords on a mocked SSH connection that returns the given command output.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Args:
        output (str | list[str]): the output that the mocked SSH connection returns.

    Returns:
        FileKeywords: the keywords under test.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    return FileKeywords(ssh_connection)


@patch("keywords.base_keyword.get_logger")
@pytest.mark.parametrize("output", [["/opt/etcd-fixed/\n", "EXISTS\n"], "/opt/etcd-fixed/\nEXISTS\n"])
def test_existing_path_is_reported_as_existing(mock_logger, output):
    """The EXISTS token is read from a list of lines and from a single string."""
    assert build_file_keywords(output).path_exists("/opt/etcd-fixed/") is True


@patch("keywords.base_keyword.get_logger")
@pytest.mark.parametrize("output", [["MISSING\n"], "MISSING\n"])
def test_missing_path_is_reported_as_missing(mock_logger, output):
    """The MISSING token means that the path does not exist."""
    assert build_file_keywords(output).path_exists("/opt/missing/") is False


@patch("keywords.base_keyword.get_logger")
def test_path_is_quoted_in_the_command(mock_logger):
    """The path is quoted for the shell, so it cannot add shell syntax to the command."""
    keywords = build_file_keywords(["MISSING\n"])
    keywords.path_exists("/opt/a b; reboot")
    assert keywords.ssh_connection.send.call_args.args[0].startswith("ls -d '/opt/a b; reboot'")
