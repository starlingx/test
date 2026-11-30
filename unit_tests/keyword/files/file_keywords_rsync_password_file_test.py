from unittest import mock

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.files.file_keywords import FileKeywords


class FakeSSHConnection:
    """Non-callable SSH connection stand-in, so the keyword hook does not wrap it as a function."""

    def __init__(self) -> None:
        """Create the recording mocks used by the tests."""
        self.send = mock.MagicMock()
        self.get_return_code = mock.MagicMock(return_value=0)
        self.get_sftp_client = mock.MagicMock()


def build_keywords() -> tuple:
    """Build FileKeywords on a mocked SSH connection that records SFTP calls.

    Returns:
        tuple: The FileKeywords object, the mocked SSH connection, the mocked SFTP client and the mocked remote file handle.
    """
    ssh_connection = FakeSSHConnection()
    sftp_client = ssh_connection.get_sftp_client.return_value
    password_handle = sftp_client.open.return_value.__enter__.return_value
    return FileKeywords(ssh_connection), ssh_connection, sftp_client, password_handle


def run_rsync(keywords: FileKeywords, direction: str, password: str) -> None:
    """Call the rsync keyword for the given direction.

    Args:
        keywords (FileKeywords): Keywords under test.
        direction (str): Either "to" or "from".
        password (str): Remote password.
    """
    if direction == "to":
        keywords.rsync_to_remote_server("/tmp/local", "192.0.2.1", "user", password, "/tmp/remote")
    else:
        keywords.rsync_from_remote_server("192.0.2.1", "user", password, "/tmp/remote", "/tmp/local")


@pytest.mark.parametrize("direction", ["to", "from"])
def test_rsync_reads_password_from_owner_only_file(direction):
    """The password goes to a 0600 file, never into the command, and the file is removed."""
    password = "Fake-Pw-123"
    keywords, ssh_connection, sftp_client, password_handle = build_keywords()
    with mock.patch("keywords.files.file_keywords.get_logger"), mock.patch("keywords.base_keyword.get_logger"), mock.patch("framework.validation.validation.get_logger"):
        run_rsync(keywords, direction, password)

        sent_command = ssh_connection.send.call_args.args[0]
        validate_str_contains(sent_command, "sshpass -f /tmp/.secret_", "Rsync command reads the password from a file")
        validate_equals(password in sent_command, False, "Password is not part of the rsync command")
        handle_calls = [call[0] for call in password_handle.method_calls]
        validate_equals(handle_calls.index("chmod") < handle_calls.index("write"), True, "Password file mode is set before the password is written")
        password_handle.chmod.assert_called_once_with(0o600)
        password_handle.write.assert_called_once_with(password)
        written_path = sftp_client.open.call_args.args[0]
        validate_str_contains(sent_command, written_path, "Rsync command uses the password file that was written")
        sftp_client.remove.assert_called_once_with(written_path)


@pytest.mark.parametrize("direction", ["to", "from"])
def test_rsync_removes_password_file_when_send_fails(direction):
    """The password file is removed even when the rsync command raises."""
    keywords, ssh_connection, sftp_client, _ = build_keywords()
    ssh_connection.send.side_effect = RuntimeError("connection lost")
    with mock.patch("keywords.files.file_keywords.get_logger"), mock.patch("keywords.base_keyword.get_logger"):
        with pytest.raises(KeywordException):
            run_rsync(keywords, direction, "Fake-Pw-123")

    written_path = sftp_client.open.call_args.args[0]
    sftp_client.remove.assert_called_once_with(written_path)


def test_missing_password_file_on_cleanup_is_ignored():
    """A password file that is already gone does not fail the keyword."""
    keywords, _, sftp_client, _ = build_keywords()
    sftp_client.remove.side_effect = FileNotFoundError("gone")
    with mock.patch("keywords.files.file_keywords.get_logger"), mock.patch("keywords.base_keyword.get_logger"):
        keywords.rsync_to_remote_server("/tmp/local", "192.0.2.1", "user", "Fake-Pw-123", "/tmp/remote")

    sftp_client.remove.assert_called_once()
