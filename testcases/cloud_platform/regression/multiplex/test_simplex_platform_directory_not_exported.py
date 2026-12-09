"""Verify a simplex system does not export the platform directory."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.linux.exportfs.exportfs_keywords import ExportfsKeywords


@mark.p2
@mark.lab_is_simplex
def test_simplex_platform_directory_not_exported() -> None:
    """Verify a simplex system does not export the platform directory.

    Preconditions:
        - Simplex system with controller-0 unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check the platform directory is not exported

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Check the platform directory is not exported")
    exports = ExportfsKeywords(ssh_connection).get_exports().get_exports_for_path("/etc/platform")
    validate_equals([export.get_client() for export in exports], [], "/etc/platform is not exported")
