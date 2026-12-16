"""Unit tests for the retry of 'system restore-complete' while the rook-ceph recovery runs."""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.backup_restore import system_restore_complete_keywords as keywords_module
from keywords.cloud_platform.backup_restore.system_restore_complete_keywords import SystemRestoreCompleteKeywords

NOT_READY_OUTPUT = ["The rook-ceph recovery is not yet complete. Try restore-complete later.\n"]
DONE_OUTPUT = ["Restore complete.\n"]


class SystemRestoreCompleteKeywordsTest(unittest.TestCase):
    """'system restore-complete' exits 0 without completing while the rook-ceph recovery is running."""

    def _run(self, outputs: list, rook_ceph_recovery_timeout: int = 2400) -> tuple:
        """Run system_restore_complete against mocks that return the given outputs in order.

        Args:
            outputs (list): Output returned by each run of the command.
            rook_ceph_recovery_timeout (int): Seconds to keep retrying.

        Returns:
            tuple: The ssh mock and the mock of the alarm wait.
        """
        ssh = NonCallableMagicMock()
        ssh.send.side_effect = outputs
        ssh.get_return_code.return_value = 0
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "get_logger"), patch.object(keywords_module, "time"), patch.object(SystemRestoreCompleteKeywords, "_wait_for_restore_alarm_cleared") as wait_for_alarm:
            keywords_module.time.time.return_value = 0
            result = SystemRestoreCompleteKeywords(ssh).system_restore_complete(rook_ceph_recovery_timeout=rook_ceph_recovery_timeout)
        self.assertTrue(result)
        return ssh, wait_for_alarm

    def test_runs_once_when_the_recovery_is_complete(self) -> None:
        """The command is not repeated when it completes at the first run."""
        ssh, wait_for_alarm = self._run([DONE_OUTPUT])
        self.assertEqual(ssh.send.call_count, 1)
        wait_for_alarm.assert_called_once()

    def test_repeats_until_the_recovery_is_complete(self) -> None:
        """The command is run again while it reports the rook-ceph recovery as not complete."""
        ssh, wait_for_alarm = self._run([NOT_READY_OUTPUT, NOT_READY_OUTPUT, DONE_OUTPUT])
        self.assertEqual(ssh.send.call_count, 3)
        wait_for_alarm.assert_called_once()

    def test_fails_when_the_recovery_never_completes(self) -> None:
        """The keyword fails once the retry time is used up."""
        with self.assertRaises(AssertionError):
            self._run([NOT_READY_OUTPUT], rook_ceph_recovery_timeout=-1)
