from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_str_contains
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_delete_input import SystemApplicationDeleteInput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.object.system_application_upload_input import SystemApplicationUploadInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_show_keywords import SystemApplicationShowKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords

# Platform-managed application that the app operations audit re-uploads when it goes missing.
PLATFORM_MANAGED_APP_NAME = "openvswitch"

# The audit runs about once a minute; leave room for a few cycles plus the upload itself.
AUDIT_AUTO_UPLOAD_TIMEOUT_SEC = 180
PURGE_TIMEOUT_SEC = 90
APP_OPERATION_TIMEOUT_SEC = 300
POLLING_SLEEP_SEC = 2


@mark.p2
def test_platform_app_auto_upload_after_delete(request: FixtureRequest) -> None:
    """Verify a platform-managed application is auto-uploaded again after being deleted.

    The app operations audit must re-create the missing application and take it to 'uploaded'. It must not
    leave an entry with a placeholder version stuck in 'uploading'.

    Args:
        request (FixtureRequest): pytest request fixture, used to register the teardown.

    Test Steps:
        - Make sure the application is in the 'uploaded' state and record its version.
        - Delete the application and wait until it is gone from the application list.
        - Wait for the audit to upload the application again and validate it reaches 'uploaded'.
        - Validate the application version is the one recorded before the delete and the upload progress is completed.

    Teardown:
        - If the application is missing, wait for the audit and upload it manually if it does not come back.
        - Apply the application again if it was applied before the test.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_name = PLATFORM_MANAGED_APP_NAME
    app_list_keywords = SystemApplicationListKeywords(ssh_connection)

    get_logger().log_setup_step(f"Make sure {app_name} is in the 'uploaded' state")
    validate_equals(app_list_keywords.is_app_present(app_name), True, f"{app_name} is present before the test")
    initial_status = app_list_keywords.get_system_application_list().get_application(app_name).get_status()

    def teardown() -> None:
        """Restore the application if the test left it missing or not in its initial state."""
        get_logger().log_teardown_step(f"Make sure {app_name} is present again")
        if not app_list_keywords.is_app_present(app_name):
            try:
                validate_equals_with_retry(lambda: app_list_keywords.is_app_present(app_name), True, f"{app_name} is auto-uploaded by the audit", timeout=AUDIT_AUTO_UPLOAD_TIMEOUT_SEC, polling_sleep_time=POLLING_SLEEP_SEC)
            except TimeoutError:
                get_logger().log_teardown_step(f"{app_name} was not auto-uploaded, uploading it manually")
                upload_input = SystemApplicationUploadInput()
                upload_input.set_app_name(app_name)
                upload_input.set_tar_file_path(f"{ConfigurationManager.get_app_config().get_base_application_path()}{app_name}*.tgz")
                SystemApplicationUploadKeywords(ssh_connection).system_application_upload(upload_input, timeout=APP_OPERATION_TIMEOUT_SEC)
        if initial_status == SystemApplicationStatusEnum.APPLIED.value:
            get_logger().log_teardown_step(f"Apply {app_name} again, it was applied before the test")
            app_list_keywords.validate_app_status(app_name, SystemApplicationStatusEnum.UPLOADED.value, timeout=APP_OPERATION_TIMEOUT_SEC)
            SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_name, timeout=APP_OPERATION_TIMEOUT_SEC)

    request.addfinalizer(teardown)

    if initial_status in (SystemApplicationStatusEnum.APPLIED.value, SystemApplicationStatusEnum.APPLY_FAILED.value):
        system_application_remove_input = SystemApplicationRemoveInput()
        system_application_remove_input.set_app_name(app_name)
        system_application_remove_input.set_force_removal(True)
        system_application_remove_input.set_timeout_in_seconds(APP_OPERATION_TIMEOUT_SEC)
        SystemApplicationRemoveKeywords(ssh_connection).system_application_remove(system_application_remove_input)
    # Also covers an application still settling from a previous operation, e.g. 'uploading'.
    app_list_keywords.validate_app_status(app_name, SystemApplicationStatusEnum.UPLOADED.value, timeout=APP_OPERATION_TIMEOUT_SEC)
    version_before_delete = app_list_keywords.get_system_application_list().get_application(app_name).get_version()

    get_logger().log_test_case_step(f"Delete {app_name}")
    system_application_delete_input = SystemApplicationDeleteInput()
    system_application_delete_input.set_app_name(app_name)
    delete_output = SystemApplicationDeleteKeywords(ssh_connection).get_system_application_delete(system_application_delete_input)
    validate_str_contains(delete_output, "deleted", f"{app_name} delete command output")

    get_logger().log_test_case_step(f"Wait until {app_name} is purged from the application list")
    validate_equals_with_retry(lambda: app_list_keywords.is_app_present(app_name), False, f"{app_name} is purged after the delete", timeout=PURGE_TIMEOUT_SEC, polling_sleep_time=POLLING_SLEEP_SEC)

    get_logger().log_test_case_step(f"Wait for the audit to auto-upload {app_name}")
    validate_equals_with_retry(lambda: app_list_keywords.is_app_present(app_name), True, f"{app_name} is auto-uploaded by the audit", timeout=AUDIT_AUTO_UPLOAD_TIMEOUT_SEC, polling_sleep_time=POLLING_SLEEP_SEC)
    app_list_keywords.validate_app_status(app_name, SystemApplicationStatusEnum.UPLOADED.value, timeout=AUDIT_AUTO_UPLOAD_TIMEOUT_SEC, polling_sleep_time=POLLING_SLEEP_SEC)

    get_logger().log_test_case_step(f"Validate {app_name} has the version it had before the delete and completed progress")
    app_object = SystemApplicationShowKeywords(ssh_connection).get_system_application_show(app_name).get_system_application_object()
    validate_equals(app_object.get_version(), version_before_delete, f"{app_name} version matches the version before the delete")
    validate_equals(app_object.get_status(), SystemApplicationStatusEnum.UPLOADED.value, f"{app_name} status after the auto-upload")
    validate_str_contains(app_object.get_progress(), "completed", f"{app_name} upload progress")
