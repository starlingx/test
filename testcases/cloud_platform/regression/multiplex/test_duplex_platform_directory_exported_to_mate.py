"""Verify a duplex system exports the platform directory only to the other controller."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.linux.exportfs.exportfs_keywords import ExportfsKeywords


@mark.p2
@mark.lab_is_duplex
def test_duplex_platform_directory_exported_to_mate() -> None:
    """Verify a duplex system exports the platform directory only to the other controller.

    Preconditions:
        - Duplex system with both controllers unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check the platform directory is exported only to the other controller
        2. Check the export is read-write

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    active = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    mate = "controller-1" if active == "controller-0" else "controller-0"

    get_logger().log_test_case_step("Check the platform directory is exported only to the other controller")
    exports = ExportfsKeywords(ssh_connection).get_exports().get_exports_for_path("/etc/platform")
    validate_equals([export.get_client() for export in exports], [mate], f"/etc/platform is exported only to {mate}")

    get_logger().log_test_case_step("Check the export is read-write")
    validate_equals("rw" in exports[0].get_options().split(","), True, "The export is read-write")
