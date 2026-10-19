"""Unit tests for VirtctlKeywords.is_vm_console_accessible.

Connected returns True, a console that is not reachable yet returns False (output logged),
and failures a retry cannot fix (virtctl missing, VM not found) raise at once.
"""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.virtctl.virtctl_keywords import VirtctlKeywords

MODULE = "keywords.cloud_platform.virtctl.virtctl_keywords"


def build_keywords(output: str, return_code: int) -> VirtctlKeywords:
    """Build VirtctlKeywords over a mocked SSH connection.

    Args:
        output (str): Output returned by send().
        return_code (int): Value returned by get_return_code().

    Returns:
        VirtctlKeywords: Keywords using the mocked connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    ssh_connection.get_return_code.return_value = return_code
    return VirtctlKeywords(ssh_connection)


@patch(f"{MODULE}.export_k8s_config", side_effect=lambda cmd: cmd)
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_console_connected(mock_base_logger, mock_logger, mock_export) -> None:
    """'Successfully connected' returns True even though 'timeout' exits 124."""
    keywords = build_keywords("Successfully connected to vm-a console. The escape sequence is ^]", 124)
    assert keywords.is_vm_console_accessible("vm-a") is True
    sent = keywords._ssh_connection.send.call_args.args[0]
    assert "|| true" not in sent and "timeout 15 virtctl console vm-a" in sent


@patch(f"{MODULE}.export_k8s_config", side_effect=lambda cmd: cmd)
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_console_not_reachable_yet(mock_base_logger, mock_logger, mock_export) -> None:
    """A transient failure returns False and logs the console output."""
    output = "Can't connect to websocket (503): dial tcp 10.0.0.9:8186: connect: connection refused"
    keywords = build_keywords(output, 1)
    assert keywords.is_vm_console_accessible("vm-a") is False
    warning = mock_logger.return_value.log_warning.call_args.args[0]
    assert "rc=1" in warning and "connection refused" in warning


@pytest.mark.parametrize(
    "output, return_code",
    [
        ("timeout: failed to run command 'virtctl': No such file or directory", 127),
        ("timeout: failed to run command 'virtctl': Permission denied", 126),
        ('virtualmachineinstance.kubevirt.io "vm-a" not found', 1),
    ],
)
@patch(f"{MODULE}.export_k8s_config", side_effect=lambda cmd: cmd)
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_console_non_transient_failure_raises(mock_base_logger, mock_logger, mock_export, output: str, return_code: int) -> None:
    """virtctl missing or not executable, or the VM not found, raises with the output."""
    keywords = build_keywords(output, return_code)
    with pytest.raises(KeywordException, match=f"rc={return_code}"):
        keywords.is_vm_console_accessible("vm-a")
