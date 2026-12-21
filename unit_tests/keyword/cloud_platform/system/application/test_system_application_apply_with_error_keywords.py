"""Unit tests for SystemApplicationApplyKeywords.system_application_apply_with_error.

A negative test expects 'system application-apply' to be refused, so the keyword has to return
the rejection text instead of failing on the non-zero return code. The tests drive it with a
mocked SSH connection, so no live system is required.
"""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords


class TestApplyWithError(unittest.TestCase):
    """Test suite for the apply keyword that returns rejections."""

    def setUp(self):
        """Silence the BaseKeyword logger."""
        self.logger_patcher = patch("keywords.base_keyword.get_logger")
        self.logger_patcher.start()

    def tearDown(self):
        """Stop the logger patcher."""
        self.logger_patcher.stop()

    def _build_keywords(self) -> SystemApplicationApplyKeywords:
        """Return an instance with a mocked SSH connection.

        Returns:
            SystemApplicationApplyKeywords: the instance under test.
        """
        keywords = SystemApplicationApplyKeywords.__new__(SystemApplicationApplyKeywords)
        object.__setattr__(keywords, "ssh_connection", NonCallableMagicMock())
        return keywords

    def test_returns_the_rejection_text_without_checking_the_return_code(self):
        """A refused apply is returned as text holding every line, and the return code is never read."""
        keywords = self._build_keywords()
        keywords.ssh_connection.send.return_value = ["Application-apply rejected: first line\n", "second line\n"]

        output = keywords.system_application_apply_with_error("my-app")

        self.assertIn("Application-apply rejected: first line", output)
        self.assertIn("second line", output)
        keywords.ssh_connection.send.assert_called_once_with(source_openrc("system application-apply my-app"))
        keywords.ssh_connection.get_return_code.assert_not_called()
