"""Tests for the luks-fs-mgr synchronization of the LUKS controller directory.

Regression tests for a defect where, after a fresh duplex install, the daemon on the
active controller read the simplex flag file only once at start. It stayed in the
"skip sync" mode, and the standby controller never received the LUKS controller data.
The fixed daemon reads the flag on every pass, so it resumes the sync on its own when
the flag goes away. The tests need a build that carries the fix.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.security.luks_fs_sync.luks_fs_sync_keywords import LuksFsSyncKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords

TEST_FILE_NAME = "pv-luks-sync-test"
NOT_SYNCED_OBSERVE_SECONDS = 30


def cleanup_sync_state(file_name: str) -> None:
    """Remove the simplex flag and the test file from both controllers.

    Args:
        file_name (str): Name of the test file in the synchronized LUKS directory.
    """
    lab_connect = LabConnectionKeywords()
    ssh_connections = [lab_connect.get_active_controller_ssh()]
    try:
        ssh_connections.append(lab_connect.get_standby_controller_ssh())
    except Exception as error:  # a lab without a standby controller has nothing more to clean
        get_logger().log_info(f"No standby controller to clean: {error}")
    for ssh_connection in ssh_connections:
        sync_keywords = LuksFsSyncKeywords(ssh_connection)
        sync_keywords.remove_simplex_flag()
        sync_keywords.remove_sync_file(file_name)


@mark.p1
@mark.lab_has_standby_controller
def test_luks_fs_sync_daemon_running_on_both_controllers():
    """The luks-fs-mgr daemon is active and watching the LUKS directory on both controllers.

    Test Steps:
        - Check the luks-fs-mgr service is active on the active controller
        - Check the luks-fs-mgr service is active on the standby controller
        - Check an inotifywait watches the LUKS controller directory on both controllers
    """
    lab_connect = LabConnectionKeywords()
    active_sync = LuksFsSyncKeywords(lab_connect.get_active_controller_ssh())
    standby_sync = LuksFsSyncKeywords(lab_connect.get_standby_controller_ssh())

    get_logger().log_test_case_step("Checking the daemon is active on both controllers")
    validate_equals(active_sync.is_daemon_active(), True, "luks-fs-mgr should be active on the active controller")
    validate_equals(standby_sync.is_daemon_active(), True, "luks-fs-mgr should be active on the standby controller")

    get_logger().log_test_case_step("Checking inotifywait watches the LUKS controller directory on both controllers")
    validate_equals(active_sync.is_inotifywait_running(), True, "inotifywait should run on the active controller")
    validate_equals(standby_sync.is_inotifywait_running(), True, "inotifywait should run on the standby controller")


@mark.p1
@mark.lab_has_standby_controller
def test_luks_fs_sync_file_reaches_standby_controller(request: FixtureRequest):
    """A file created and deleted on the active controller is replicated to the standby controller.

    Test Steps:
        - Create a test file in the LUKS controller directory on the active controller
        - Verify the file appears on the standby controller
        - Delete the file on the active controller
        - Verify the file is removed from the standby controller
    """
    lab_connect = LabConnectionKeywords()
    active_sync = LuksFsSyncKeywords(lab_connect.get_active_controller_ssh())
    standby_sync = LuksFsSyncKeywords(lab_connect.get_standby_controller_ssh())
    request.addfinalizer(lambda: cleanup_sync_state(TEST_FILE_NAME))

    get_logger().log_test_case_step("Creating the test file on the active controller")
    active_sync.write_sync_file(TEST_FILE_NAME, "test")

    get_logger().log_test_case_step("Verifying the file appears on the standby controller")
    standby_sync.wait_for_sync_file(TEST_FILE_NAME, should_exist=True)

    get_logger().log_test_case_step("Deleting the test file on the active controller")
    active_sync.remove_sync_file(TEST_FILE_NAME)

    get_logger().log_test_case_step("Verifying the file is removed from the standby controller")
    standby_sync.wait_for_sync_file(TEST_FILE_NAME, should_exist=False)


@mark.p0
@mark.lab_has_standby_controller
def test_luks_fs_sync_resumes_without_daemon_restart(request: FixtureRequest):
    """The daemon resumes the sync by itself when the simplex flag goes away.

    Test Steps:
        - Record the daemon process ID and the daemon log line counts
        - Create the simplex flag and verify the daemon logs that it skips the sync
        - Create a test file and verify it does not reach the standby controller
        - Remove the simplex flag and verify the daemon logs that it resumes the sync
        - Verify the test file reaches the standby controller
        - Verify the daemon process ID is unchanged (the daemon was not restarted)
    """
    lab_connect = LabConnectionKeywords()
    active_sync = LuksFsSyncKeywords(lab_connect.get_active_controller_ssh())
    standby_sync = LuksFsSyncKeywords(lab_connect.get_standby_controller_ssh())
    request.addfinalizer(lambda: cleanup_sync_state(TEST_FILE_NAME))

    get_logger().log_test_case_step("Recording the daemon process ID and the log line counts")
    initial_pid = active_sync.get_daemon_pid()
    skip_baseline = active_sync.get_daemon_log_line_count(active_sync.MSG_SIMPLEX_DETECTED)
    resume_baseline = active_sync.get_daemon_log_line_count(active_sync.MSG_SIMPLEX_RESUMED)

    get_logger().log_test_case_step("Creating the simplex flag and waiting for the daemon to skip the sync")
    active_sync.create_simplex_flag()
    active_sync.wait_for_log_message(active_sync.MSG_SIMPLEX_DETECTED, skip_baseline)

    get_logger().log_test_case_step("Creating the test file and verifying it is not synchronized while the flag exists")
    active_sync.write_sync_file(TEST_FILE_NAME, "test")
    validate_equals(
        standby_sync.stays_absent(TEST_FILE_NAME, NOT_SYNCED_OBSERVE_SECONDS),
        True,
        "The test file should not reach the standby controller while the simplex flag exists",
    )

    get_logger().log_test_case_step("Removing the simplex flag and waiting for the daemon to resume the sync")
    active_sync.remove_simplex_flag()
    active_sync.wait_for_log_message(active_sync.MSG_SIMPLEX_RESUMED, resume_baseline)

    get_logger().log_test_case_step("Verifying the test file reaches the standby controller")
    standby_sync.wait_for_sync_file(TEST_FILE_NAME, should_exist=True)

    get_logger().log_test_case_step("Verifying the daemon was not restarted")
    validate_equals(active_sync.get_daemon_pid(), initial_pid, "The luks-fs-mgr process ID should not change")


@mark.p1
@mark.lab_has_standby_controller
def test_luks_fs_sync_works_after_swact(request: FixtureRequest):
    """The sync works from the new active controller after a swact.

    Test Steps:
        - Swact the controllers
        - Create a test file on the new active controller
        - Verify the file appears on the new standby controller
        - Swact back to restore the original active controller
    """
    lab_connect = LabConnectionKeywords()
    ssh_connection = lab_connect.get_active_controller_ssh()
    original_active = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()

    def restore_original_state() -> None:
        """Remove the test file and make the original controller active again."""
        cleanup_sync_state(TEST_FILE_NAME)
        active_ssh = LabConnectionKeywords().get_active_controller_ssh()
        current_active = SystemHostListKeywords(active_ssh).get_active_controller().get_host_name()
        if current_active != original_active:
            SystemHostSwactKeywords(active_ssh).host_swact()

    request.addfinalizer(restore_original_state)

    get_logger().log_test_case_step("Swacting the controllers")
    SystemHostSwactKeywords(ssh_connection).host_swact()

    get_logger().log_test_case_step("Creating the test file on the new active controller")
    new_active_sync = LuksFsSyncKeywords(lab_connect.get_active_controller_ssh())
    new_standby_sync = LuksFsSyncKeywords(lab_connect.get_standby_controller_ssh())
    new_active_sync.write_sync_file(TEST_FILE_NAME, "test")

    get_logger().log_test_case_step("Verifying the file appears on the new standby controller")
    new_standby_sync.wait_for_sync_file(TEST_FILE_NAME, should_exist=True)


@mark.p2
@mark.lab_is_simplex
def test_luks_fs_sync_skipped_on_simplex_system():
    """On a simplex system the daemon skips the sync.

    Test Steps:
        - Check the luks-fs-mgr service is active
        - Check the simplex flag exists
        - Check the daemon logged that it skips the sync (in the live or a rotated log)
    """
    sync_keywords = LuksFsSyncKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the daemon is active and the simplex flag exists")
    validate_equals(sync_keywords.is_daemon_active(), True, "luks-fs-mgr should be active")
    validate_equals(sync_keywords.simplex_flag_exists(), True, "The simplex flag should exist on a simplex system")

    get_logger().log_test_case_step("Checking the daemon logged that it skips the sync")
    skip_count = sync_keywords.get_daemon_log_line_count(sync_keywords.MSG_SIMPLEX_DETECTED)
    validate_equals(skip_count > 0, True, "The daemon log should show that the sync is skipped on a simplex system")
