"""Unit tests for EventListKeywords.get_event_list command building."""

from typing import List
from unittest.mock import patch

from keywords.cloud_platform.fault_management.events.event_list_keywords import EventListKeywords


class FakeSSHConnection:
    """Records the commands sent and answers with an empty event list and return code 0."""

    def __init__(self) -> None:
        """Start with no command sent."""
        self.sent: List[str] = []

    def send(self, cmd: str) -> List[str]:
        """Record a command.

        Args:
            cmd (str): Command.

        Returns:
            List[str]: No output lines.
        """
        self.sent.append(cmd)
        return []

    def get_return_code(self) -> int:
        """Return code of the last command.

        Returns:
            int: Always 0.
        """
        return 0


def _sent_command(**kwargs: object) -> str:
    """Run get_event_list against a fake SSH connection and return the command it sent.

    Args:
        **kwargs (object): Arguments for get_event_list.

    Returns:
        str: The command sent.
    """
    ssh_connection = FakeSSHConnection()
    # The framework logger refuses to run without a Logger Configuration; the BaseKeyword logging hook uses it.
    # The patch is scoped to this call so no other test sees a mocked logger.
    with patch("keywords.base_keyword.get_logger"):
        EventListKeywords(ssh_connection).get_event_list(**kwargs)
    return ssh_connection.sent[0]


def test_get_event_list_without_options():
    """No limit and no filter: plain fm event-list."""
    assert _sent_command().endswith("fm event-list --nowrap")


def test_get_event_list_with_limit():
    """A limit adds -l."""
    assert _sent_command(limit=500).endswith("fm event-list --nowrap -l 500")


def test_get_event_list_with_event_log_id_filters_on_the_server():
    """An event log ID adds a -q query after the limit."""
    assert _sent_command(limit=500, event_log_id="700.001").endswith("fm event-list --nowrap -l 500 -q event_log_id=700.001")
