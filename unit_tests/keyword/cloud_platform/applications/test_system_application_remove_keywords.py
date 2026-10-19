"""Contract for cleaning up an application only when it is in a failed state."""

from unittest.mock import NonCallableMock, patch

import pytest

from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords

REMOVE_KEYWORDS_MODULE = "keywords.cloud_platform.system.application.system_application_remove_keywords"


@pytest.mark.parametrize("is_failed", [True, False])
def test_cleanup_app_if_failed(is_failed: bool) -> None:
    """Only an application in a failed state is cleaned up; the caller is told which happened."""
    with patch("keywords.base_keyword.get_logger"), patch(f"{REMOVE_KEYWORDS_MODULE}.get_logger"):
        keywords = SystemApplicationRemoveKeywords(NonCallableMock())
        with patch.object(SystemApplicationListKeywords, "is_app_in_failed_state", return_value=is_failed) as failed_check, patch.object(keywords, "cleanup_app_if_present") as cleanup:
            assert keywords.cleanup_app_if_failed("app", force_removal=True, force_deletion=True, timeout_in_seconds=300) is is_failed
            failed_check.assert_called_once_with("app")
            if is_failed:
                cleanup.assert_called_once_with("app", True, True, 300, -1)
            else:
                cleanup.assert_not_called()


def test_cleanup_app_if_failed_propagates_cleanup_errors() -> None:
    """A failed cleanup must not be reported as success."""
    with patch("keywords.base_keyword.get_logger"), patch(f"{REMOVE_KEYWORDS_MODULE}.get_logger"):
        keywords = SystemApplicationRemoveKeywords(NonCallableMock())
        with patch.object(SystemApplicationListKeywords, "is_app_in_failed_state", return_value=True), patch.object(keywords, "cleanup_app_if_present", side_effect=AssertionError("delete failed")):
            with pytest.raises(AssertionError):
                keywords.cleanup_app_if_failed("app")
