"""Verify the system mode of a multiplex system can not be changed."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.rest.configuration.system.update_system_keywords import UpdateSystemKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.modify.system_modify_keywords import SystemModifyKeywords
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords


@mark.p1
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_system_mode_change_rejected(request: FixtureRequest) -> None:
    """Verify the system mode of a multiplex system can not be changed.

    Preconditions:
        - All-in-one system with the system mode multiplex

    Setup:
        - None

    Test Steps:
        1. Check the CLI rejects a change to duplex and duplex-direct
        2. Check the CLI rejects a change to simplex
        3. Check the REST API rejects a change to duplex, duplex-direct and simplex
        4. Check the system mode is still multiplex

    Teardown:
        - Restore the multiplex system mode if it was changed

    Args:
        request (FixtureRequest): Request used to register the finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_show_keywords = SystemShowKeywords(ssh_connection)
    system_modify_keywords = SystemModifyKeywords(ssh_connection)
    system_show_object = system_show_keywords.system_show().get_system_show_object()
    system_uuid = system_show_object.get_uuid()
    validate_equals(system_show_object.get_system_mode(), "multiplex", "The system mode is multiplex")

    def restore_system_mode() -> None:
        get_logger().log_teardown_step("Restore the multiplex system mode if it was changed")
        if system_show_keywords.system_show().get_system_show_object().get_system_mode() != "multiplex":
            UpdateSystemKeywords().patch_system_mode(system_uuid, "multiplex")

    request.addfinalizer(restore_system_mode)

    get_logger().log_test_case_step("Check the CLI rejects a change to duplex and duplex-direct")
    for system_mode in ["duplex", "duplex-direct"]:
        error = system_modify_keywords.system_modify_system_mode_with_error(system_mode)
        validate_str_contains(error, f"Cannot modify system mode from multiplex to {system_mode}", f"The CLI rejects {system_mode}")

    get_logger().log_test_case_step("Check the CLI rejects a change to simplex")
    error = system_modify_keywords.system_modify_system_mode_with_error("simplex")
    validate_str_contains(error, "Invalid value for system_mode, it can only be modified to 'duplex' or 'duplex-direct'", "The CLI rejects simplex")

    get_logger().log_test_case_step("Check the REST API rejects a change to duplex, duplex-direct and simplex")
    for system_mode in ["duplex", "duplex-direct", "simplex"]:
        response = UpdateSystemKeywords().patch_system_mode(system_uuid, system_mode)
        validate_equals(response.get_status_code(), 400, f"The REST API rejects {system_mode}")
        validate_str_contains(str(response.get_json_content()), f"Cannot modify system mode from multiplex to {system_mode}", f"The REST API explains why {system_mode} is rejected")

    get_logger().log_test_case_step("Check the system mode is still multiplex")
    validate_equals(system_show_keywords.system_show().get_system_show_object().get_system_mode(), "multiplex", "The system mode is unchanged")
