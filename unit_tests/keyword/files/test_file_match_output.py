"""Unit tests for FileMatchOutput and FileKeywords.get_file_matches."""

from unittest.mock import MagicMock, patch

from keywords.files.file_keywords import FileKeywords
from keywords.files.object.file_match_output import FileMatchOutput

PROMPT = "sysadmin@controller-0:~$"


class FakeSshConnection:
    """SSH double; a plain class because BaseKeyword wraps callable attributes such as MagicMock."""

    def __init__(self, output: list[str]):
        """Constructor.

        Args:
            output (list[str]): Lines returned by the sudo command.
        """
        self.output = output
        self.sudo_commands = []

    def send_as_sudo(self, command: str) -> list[str]:
        """Record the sudo command and return the canned output.

        Args:
            command (str): Command sent.

        Returns:
            list[str]: Canned output lines.
        """
        self.sudo_commands.append(command)
        return self.output


def test_output_accepts_string_and_list_and_drops_prompt_and_blanks() -> None:
    """A string and a list parse to the same lines, without blank lines or the prompt."""
    assert FileMatchOutput(f"a\n\n b \n{PROMPT}").get_matching_lines() == ["a", "b"]
    assert FileMatchOutput(["a", "", " b ", PROMPT]).get_matching_lines() == ["a", "b"]


def test_output_with_only_the_prompt_has_no_matches() -> None:
    """A grep that matched nothing still ends with the prompt, which is not a match."""
    output = FileMatchOutput([PROMPT])
    assert output.get_matching_lines() == []
    assert output.has_matches() is False


def test_output_with_matches_reports_them() -> None:
    """Matching lines are returned and has_matches is True."""
    output = FileMatchOutput(f"cgroupRoot: /k8s-infra\n{PROMPT}")
    assert output.get_matching_lines() == ["cgroupRoot: /k8s-infra"]
    assert output.has_matches() is True


@patch("keywords.base_keyword.get_logger", MagicMock())
def test_get_file_matches_greps_the_file_and_returns_parsed_output() -> None:
    """The keyword greps the given file with sudo and parses the result."""
    ssh = FakeSshConnection(["k8sinfra line", PROMPT])
    output = FileKeywords(ssh).get_file_matches("/usr/bin/script.sh", "k8sinfra")
    assert output.get_matching_lines() == ["k8sinfra line"]
    assert ssh.sudo_commands == ["grep -E 'k8sinfra' /usr/bin/script.sh || true"]
