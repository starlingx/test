"""Unit tests for the settle and cleanup paths of SystemApplicationRemoveKeywords.

cleanup_app_if_present is shared by many tests, so its default path must stay as it was apart from
the removal of an apply-failed application, and the settle_in_progress path must only add the
settling of in-progress statuses and the re-removal of a remove-failed application. The status
reads and the sub-keywords are mocked, so no live system is required.
"""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.system.application.system_application_remove_keywords import IN_PROGRESS_STATUSES, SystemApplicationRemoveKeywords

MODULE = "keywords.cloud_platform.system.application.system_application_remove_keywords"
APP_NAME = "sample-app"


class TestSettleAppStatus(unittest.TestCase):
    """Test suite for settle_app_status."""

    def setUp(self) -> None:
        """Silence the loggers and build the keywords with a mocked SSH connection."""
        for target in ("keywords.base_keyword.get_logger", f"{MODULE}.get_logger"):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.keywords = SystemApplicationRemoveKeywords(NonCallableMagicMock())

    def _settle(self, statuses: list, wait_result: str = "uploaded") -> tuple:
        """Run settle_app_status with a scripted sequence of status reads.

        Args:
            statuses (list): Successive values returned by the status read.
            wait_result (str): Status returned by the wait for a terminal status.

        Returns:
            tuple: The settled status, the abort class mock, the list keywords mock and the delete-wait mock.
        """
        with patch.object(self.keywords, "_get_app_status", side_effect=statuses), patch(f"{MODULE}.SystemApplicationAbortKeywords") as abort_class, patch(f"{MODULE}.SystemApplicationListKeywords") as list_class, patch(f"{MODULE}.validate_equals_with_retry") as delete_wait:
            list_class.return_value.validate_app_status_in_list.return_value = wait_result
            settled = self.keywords.settle_app_status(APP_NAME, 90, 3)
        return settled, abort_class, list_class.return_value, delete_wait

    def test_applying_and_updating_are_aborted_then_awaited(self) -> None:
        """An apply or update in progress is aborted, then the wait ends on a terminal status."""
        for status in ("applying", "updating"):
            with self.subTest(status=status):
                settled, abort_class, list_keywords, _ = self._settle([status, status], wait_result="apply-failed")
                self.assertEqual(settled, "apply-failed")
                abort_class.return_value.system_application_abort.assert_called_once_with(APP_NAME)
                args, kwargs = list_keywords.validate_app_status_in_list.call_args
                self.assertEqual(args[0], APP_NAME)
                self.assertEqual(kwargs, {"timeout": 90, "polling_sleep_time": 3})
                terminal_statuses = args[1]
                self.assertTrue(set(terminal_statuses).isdisjoint(IN_PROGRESS_STATUSES))
                self.assertIn("applied", terminal_statuses)
                self.assertIn("apply-failed", terminal_statuses)

    def test_apply_that_finished_before_the_abort_is_not_aborted(self) -> None:
        """The status is re-read before the abort, so a finished apply is returned and not aborted."""
        settled, abort_class, list_keywords, _ = self._settle(["applying", "applied"])
        self.assertEqual(settled, "applied")
        abort_class.assert_not_called()
        list_keywords.validate_app_status_in_list.assert_not_called()

    def test_other_in_progress_statuses_are_waited_for_not_aborted(self) -> None:
        """Uploading and removing are waited for without an abort."""
        for status in ("uploading", "removing"):
            with self.subTest(status=status):
                settled, abort_class, list_keywords, _ = self._settle([status], wait_result="uploaded")
                self.assertEqual(settled, "uploaded")
                abort_class.assert_not_called()
                list_keywords.validate_app_status_in_list.assert_called_once()

    def test_timeout_of_the_wait_propagates(self) -> None:
        """A status that never settles fails the cleanup instead of being ignored."""
        with patch.object(self.keywords, "_get_app_status", side_effect=["removing"]), patch(f"{MODULE}.SystemApplicationListKeywords") as list_class:
            list_class.return_value.validate_app_status_in_list.side_effect = TimeoutError("still removing")
            with self.assertRaisesRegex(TimeoutError, "still removing"):
                self.keywords.settle_app_status(APP_NAME, 90, 3)


class TestCleanupAppIfPresent(unittest.TestCase):
    """Test suite for cleanup_app_if_present, default path and settle_in_progress path."""

    def setUp(self) -> None:
        """Silence the loggers and build the keywords with a mocked SSH connection."""
        for target in ("keywords.base_keyword.get_logger", f"{MODULE}.get_logger"):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.keywords = SystemApplicationRemoveKeywords(NonCallableMagicMock())

    def _cleanup(self, present: bool = True, applied_or_failed: bool = False, settled_status: str = None, **cleanup_arguments: object) -> dict:
        """Run cleanup_app_if_present with mocked collaborators.

        Args:
            present (bool): Whether the application is in the application list.
            applied_or_failed (bool): Whether the application is applied or apply-failed.
            settled_status (str): Status returned by settle_app_status.
            **cleanup_arguments (object): Arguments passed to cleanup_app_if_present.

        Returns:
            dict: The mocks of the collaborators, by name.
        """
        with patch(f"{MODULE}.SystemApplicationListKeywords") as list_class, patch(f"{MODULE}.SystemApplicationApplyKeywords") as apply_class, patch(f"{MODULE}.SystemApplicationDeleteKeywords") as delete_class, patch.object(self.keywords, "settle_app_status", return_value=settled_status) as settle, patch.object(self.keywords, "system_application_remove") as remove, patch.object(self.keywords, "system_application_remove_and_delete_app") as remove_and_delete:
            list_class.return_value.is_app_present.return_value = present
            apply_class.return_value.is_applied_or_failed.return_value = applied_or_failed
            self.keywords.cleanup_app_if_present(APP_NAME, **cleanup_arguments)
        return {"settle": settle, "remove": remove, "remove_and_delete": remove_and_delete, "delete": delete_class.return_value.get_system_application_delete}

    def test_default_path_removes_and_deletes_an_applied_or_apply_failed_app(self) -> None:
        """Without settle_in_progress an applied or apply-failed application is removed then deleted, and nothing is settled."""
        mocks = self._cleanup(applied_or_failed=True, force_removal=True, force_deletion=True, timeout_in_seconds=60, check_interval_in_seconds=5)
        mocks["remove_and_delete"].assert_called_once_with(APP_NAME, True, True, 60, 5)
        mocks["settle"].assert_not_called()
        mocks["remove"].assert_not_called()
        mocks["delete"].assert_not_called()

    def test_default_path_only_deletes_an_uploaded_app(self) -> None:
        """Any other status is deleted directly, with the requested force flag."""
        mocks = self._cleanup(applied_or_failed=False, force_deletion=True)
        mocks["remove_and_delete"].assert_not_called()
        mocks["settle"].assert_not_called()
        mocks["remove"].assert_not_called()
        delete_input = mocks["delete"].call_args.args[0]
        self.assertEqual(delete_input.get_app_name(), APP_NAME)
        self.assertTrue(delete_input.get_force_deletion())

    def test_settle_path_removes_a_remove_failed_app_again_then_deletes_it(self) -> None:
        """A remove-failed application is removed again with the force flag and the settle budget, then deleted."""
        mocks = self._cleanup(applied_or_failed=False, settled_status="remove-failed", force_removal=True, force_deletion=True, timeout_in_seconds=60, check_interval_in_seconds=5, settle_in_progress=True)
        remove_input = mocks["remove"].call_args.args[0]
        self.assertEqual(remove_input.get_app_name(), APP_NAME)
        self.assertTrue(remove_input.get_force_removal())
        self.assertEqual(remove_input.get_timeout_in_seconds(), 60)
        self.assertEqual(remove_input.get_check_interval_in_seconds(), 5)
        mocks["remove_and_delete"].assert_not_called()
        mocks["delete"].assert_called_once()
