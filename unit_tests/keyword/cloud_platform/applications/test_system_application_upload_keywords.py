"""Contract for uploading an application only when no usable copy is present."""

from unittest.mock import NonCallableMock, patch

import pytest

from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords

UPLOAD_KEYWORDS_MODULE = "keywords.cloud_platform.system.application.system_application_upload_keywords"


@pytest.mark.parametrize(
    "was_failed, is_present, expect_upload",
    [
        (True, False, True),  # failed -> cleaned up -> uploaded again
        (False, False, True),  # absent -> uploaded
        (False, True, False),  # present and healthy -> upload skipped
    ],
)
def test_upload_app_if_needed(was_failed: bool, is_present: bool, expect_upload: bool) -> None:
    """Upload only when the app was failed (and cleaned up) or is absent."""
    with patch("keywords.base_keyword.get_logger"), patch(f"{UPLOAD_KEYWORDS_MODULE}.get_logger"):
        keywords = SystemApplicationUploadKeywords(NonCallableMock())
        with patch.object(SystemApplicationRemoveKeywords, "cleanup_app_if_failed", return_value=was_failed) as cleanup, patch.object(SystemApplicationListKeywords, "is_app_present", return_value=is_present), patch.object(keywords, "system_application_upload") as upload:
            keywords.upload_app_if_needed("app", "/charts/app.tgz", timeout=120)
            cleanup.assert_called_once_with("app", force_removal=True, force_deletion=True, timeout_in_seconds=120)
            if expect_upload:
                upload.assert_called_once()
                upload_input = upload.call_args.args[0]
                assert (upload_input.get_app_name(), upload_input.get_tar_file_path()) == ("app", "/charts/app.tgz")
                assert upload.call_args.kwargs == {"timeout": 120, "polling_sleep_time": 5}
            else:
                upload.assert_not_called()
