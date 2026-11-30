import contextlib
from unittest import mock

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.security.lockout.session_lockout_keywords import SessionLockoutKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.system_test.patching_keywords import PatchingKeywords


class FakeSSHConnection:
    """Non-callable SSH connection stand-in, so the keyword hook does not wrap it as a function."""

    def __init__(self) -> None:
        """Create the recording mocks used by the tests."""
        self.send = mock.MagicMock(return_value=["Permission denied"])
        self.get_return_code = mock.MagicMock(return_value=0)
        self.get_sftp_client = mock.MagicMock()


@contextlib.contextmanager
def quiet_logger():
    """Replace the logger in every module these tests touch, including the validation helpers.

    Yields:
        None: The patches stay active for the length of the with block.
    """
    targets = [
        "keywords.files.file_keywords.get_logger",
        "keywords.base_keyword.get_logger",
        "keywords.cloud_platform.security.lockout.session_lockout_keywords.get_logger",
        "keywords.system_test.patching_keywords.get_logger",
        "framework.validation.validation.get_logger",
    ]
    with contextlib.ExitStack() as stack:
        for target in targets:
            stack.enter_context(mock.patch(target))
        yield


def test_lockout_password_file_is_removed_after_each_attempt():
    """Each failed login reads the password from a file that is removed afterwards."""
    ssh_connection = FakeSSHConnection()
    sftp_client = ssh_connection.get_sftp_client.return_value
    password = "Fake-Pw-456"
    with quiet_logger():
        SessionLockoutKeywords(ssh_connection).simulate_failed_ssh_logins("192.0.2.2", "user", password, 2)
        sent_commands = [call.args[0] for call in ssh_connection.send.call_args_list]
        validate_equals(len(sent_commands), 2, "One login command per attempt")
        for command in sent_commands:
            validate_str_contains(command, "sshpass -f /tmp/.secret_", "Login command reads the password from a file")
            validate_equals(password in command, False, "Password is not part of the login command")
        validate_equals(sftp_client.remove.call_count, 2, "Password file removed after each attempt")


def test_lockout_password_file_is_removed_when_login_raises():
    """The password file is removed even when the login command raises."""
    ssh_connection = FakeSSHConnection()
    ssh_connection.send.side_effect = RuntimeError("connection lost")
    sftp_client = ssh_connection.get_sftp_client.return_value
    with quiet_logger():
        with pytest.raises(RuntimeError, match="connection lost"):
            SessionLockoutKeywords(ssh_connection).simulate_failed_ssh_logins("192.0.2.2", "user", "Fake-Pw-456", 1)
        validate_equals(sftp_client.remove.call_count, 1, "Password file removed after the login raised")


def test_patching_upload_passes_password_in_environment_only():
    """The results upload gets the password through SSHPASS, never in the command line."""
    patch_config = {"server": "192.0.2.3", "user": "uploader", "password": "Fake-Pw-789", "log_path": "/srv/logs"}
    keywords = PatchingKeywords(FakeSSHConnection())
    with quiet_logger():
        with mock.patch("keywords.system_test.patching_keywords.subprocess.run") as run_mock:
            keywords.copy_results_to_server("/tmp/results", patch_config)
        cmd = run_mock.call_args.args[0]
        validate_equals(cmd[:2], ["sshpass", "-e"], "Upload runs through sshpass -e")
        validate_equals(any("Fake-Pw-789" in part for part in cmd), False, "Password is not in the upload command")
        validate_equals(run_mock.call_args.kwargs["env"]["SSHPASS"], "Fake-Pw-789", "Password is passed in SSHPASS")


def test_secret_write_failure_removes_partial_file_and_raises_keyword_exception():
    """A failed write removes the partial file, and the rsync keyword raises KeywordException."""
    ssh_connection = FakeSSHConnection()
    sftp_client = ssh_connection.get_sftp_client.return_value
    password_handle = sftp_client.open.return_value.__enter__.return_value
    password_handle.write.side_effect = OSError("disk full")
    keywords = FileKeywords(ssh_connection)
    with quiet_logger():
        with pytest.raises(KeywordException, match="disk full"):
            keywords.rsync_to_remote_server("/tmp/local", "192.0.2.1", "user", "Fake-Pw-123", "/tmp/remote")
        written_path = sftp_client.open.call_args.args[0]
        sftp_client.remove.assert_called_once_with(written_path)
        validate_equals(ssh_connection.send.called, False, "No rsync command runs after the write failed")


def test_cleanup_error_does_not_hide_rsync_error():
    """A failing cleanup is logged as a warning and the original rsync error is raised."""
    ssh_connection = FakeSSHConnection()
    ssh_connection.send.side_effect = RuntimeError("rsync exploded")
    sftp_client = ssh_connection.get_sftp_client.return_value
    sftp_client.remove.side_effect = ConnectionResetError("sftp dead")
    keywords = FileKeywords(ssh_connection)
    with quiet_logger():
        with pytest.raises(KeywordException, match="rsync exploded"):
            keywords.rsync_from_remote_server("192.0.2.1", "user", "Fake-Pw-123", "/tmp/remote", "/tmp/local")
