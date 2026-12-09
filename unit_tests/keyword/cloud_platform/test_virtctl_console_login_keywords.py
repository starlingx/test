"""Unit tests for the output checks in VirtctlKeywords.login_to_vm and verify_vm_console_accessible.

send_expect_prompts moves on when a prompt times out and the return code is then virtctl's exit
status, so each keyword also checks that the prompt it waits for was actually seen. The fake SSH
connection records the output each prompt would have captured; a prompt that never matched
captures nothing.
"""

from contextlib import contextmanager
from typing import Any, Iterator
from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.prompt_response import PromptResponse
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.virtctl.virtctl_keywords import VirtctlKeywords

MODULE = "keywords.cloud_platform.virtctl.virtctl_keywords"

# login_to_vm prompt order: VM name, login:, password, guest shell prompt, controller shell prompt.
GUEST_SHELL_PROMPT = 3
# verify_vm_console_accessible prompt order: connect banner, controller shell prompt.
CONNECT_BANNER_PROMPT = 0

GUEST_SHELL_OUTPUT = "Welcome\r\ncirros@vm-a:~$ "
CONNECT_BANNER_OUTPUT = "Successfully connected to vm-a console. The escape sequence is ^]\r\n"


@contextmanager
def patched_loggers() -> Iterator[None]:
    """Patch the loggers used by the keyword, its base class and the validators.

    Yields:
        Iterator[None]: Control while the loggers are patched.
    """
    with patch("framework.validation.validation.get_logger"), patch(f"{MODULE}.get_logger"), patch("keywords.base_keyword.get_logger"):
        yield


def build_keywords(captured_output: dict[int, str], return_code: int) -> VirtctlKeywords:
    """Build VirtctlKeywords over a mocked SSH connection that records prompt output.

    Args:
        captured_output (dict[int, str]): Output captured by the prompt at each index; prompts
            not listed captured nothing, as if they timed out.
        return_code (int): Value returned by get_return_code().

    Returns:
        VirtctlKeywords: Keywords using the mocked connection.
    """

    def record_prompt_output(command: str, prompts: list[PromptResponse], **kwargs: Any) -> list[str]:
        for index, output in captured_output.items():
            prompts[index].set_complete_output(output)
        return []

    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send_expect_prompts.side_effect = record_prompt_output
    ssh_connection.get_return_code.return_value = return_code
    return VirtctlKeywords(ssh_connection)


def test_login_to_vm_reaches_guest_shell() -> None:
    """The login succeeds when the guest shell prompt was seen and virtctl exited 0."""
    keywords = build_keywords({GUEST_SHELL_PROMPT: GUEST_SHELL_OUTPUT}, return_code=0)
    with patched_loggers():
        keywords.login_to_vm("vm-a", "cirros", "secret")


@pytest.mark.parametrize("captured_output", [{}, {GUEST_SHELL_PROMPT: "Successfully connected to vm-a console.\r\nvm-a login: "}])
def test_login_to_vm_fails_when_guest_shell_not_seen(captured_output: dict[int, str]) -> None:
    """A guest shell prompt that never matched fails the login even though virtctl exited 0."""
    keywords = build_keywords(captured_output, return_code=0)
    with patched_loggers(), pytest.raises(Exception, match="Validation Failed"):
        keywords.login_to_vm("vm-a", "cirros", "secret")


def test_login_to_vm_still_validates_return_code() -> None:
    """The return code is still validated when the guest shell prompt was seen."""
    keywords = build_keywords({GUEST_SHELL_PROMPT: GUEST_SHELL_OUTPUT}, return_code=1)
    with patched_loggers(), pytest.raises(AssertionError, match="Return code was 1"):
        keywords.login_to_vm("vm-a", "cirros", "secret")


def test_verify_vm_console_accessible_banner_seen() -> None:
    """The check succeeds when the connect banner was seen and virtctl exited 0."""
    keywords = build_keywords({CONNECT_BANNER_PROMPT: CONNECT_BANNER_OUTPUT}, return_code=0)
    with patched_loggers():
        keywords.verify_vm_console_accessible("vm-a")


def test_verify_vm_console_accessible_fails_when_banner_not_seen() -> None:
    """A connect banner that never matched fails the check even though virtctl exited 0."""
    keywords = build_keywords({}, return_code=0)
    with patched_loggers(), pytest.raises(Exception, match="Validation Failed"):
        keywords.verify_vm_console_accessible("vm-a")


def test_verify_vm_console_accessible_still_validates_return_code() -> None:
    """The return code is still validated when the connect banner was seen."""
    keywords = build_keywords({CONNECT_BANNER_PROMPT: CONNECT_BANNER_OUTPUT}, return_code=1)
    with patched_loggers(), pytest.raises(AssertionError, match="Return code was 1"):
        keywords.verify_vm_console_accessible("vm-a")
