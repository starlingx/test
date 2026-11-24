from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than, validate_greater_than_with_retry, validate_not_equals, validate_str_contains
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_delete_input import SystemApplicationDeleteInput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.object.system_application_update_input import SystemApplicationUpdateInput
from keywords.cloud_platform.system.application.object.system_application_upload_input import SystemApplicationUploadInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_plugin_keywords import SystemApplicationPluginKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_show_keywords import SystemApplicationShowKeywords
from keywords.cloud_platform.system.application.system_application_update_keywords import SystemApplicationUpdateKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.date.date_keywords import DateKeywords
from keywords.linux.log.log_grep_keywords import LogGrepKeywords
from keywords.linux.mount.mount_keywords import MountKeywords

SYSINV_LOG_PATH = "/var/log/sysinv.log"
SYSINV_CONDUCTOR_SERVICE = "sysinv-conductor"
SYSINV_CONDUCTOR_RESTART_TIMEOUT_SECONDS = 300

# Messages logged by the sysinv PluginManager.
DISCOVERY_COMPLETED_PATTERN = "PluginManager: Successfully loaded plugins from namespaces"
PLUGIN_DISABLED_PATTERN = "PluginManager: Disabled plugin directory"
PLUGIN_DEACTIVATED_PATTERN = "PluginManager: Successfully deactivate plugins from path"
PLUGIN_DIRECTORY_REMOVED_PATTERN = "PluginManager: Removing plugin directory"
PLUGIN_LOADED_FROM_PATH_PATTERN = "PluginManager: Loaded "
PLUGINS_LOADED_FROM_PATH_PATTERN = "PluginManager: Successfully loaded plugins from "
PLUGIN_ERROR_PATTERNS = [
    "PluginManager: Could not load plugin",
    "PluginManager: Failed",
    "Error while activating plugins",
]

# Plugin namespaces that must be enumerated by the PluginManager at discovery time.
PLUGIN_NAMESPACES = [
    "systemconfig.helm_applications",
    "systemconfig.fluxcd.kustomize_ops",
    "systemconfig.app_lifecycle",
]

# Platform applications that ship their own plugins and are used as test targets.
LIFECYCLE_APP_NAME = "snmp"
NEW_APP_NAME = "metrics-server"

APP_OPERATION_TIMEOUT_SECONDS = 600
ROOK_CEPH_OPERATION_TIMEOUT_SECONDS = 1800
POLLING_SLEEP_TIME_SECONDS = 5
HOME_PATH = "/home/sysadmin/"


def count_plugin_manager_errors(ssh_connection: SSHConnection, since_timestamp: str) -> int:
    """Count the PluginManager error messages logged in sysinv.log since a timestamp.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        since_timestamp (str): Controller time to start from, from DateKeywords.get_current_datetime().

    Returns:
        int: Number of PluginManager error lines logged since the timestamp.
    """
    log_grep_keywords = LogGrepKeywords(ssh_connection)
    return sum(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, since_timestamp, pattern) for pattern in PLUGIN_ERROR_PATTERNS)


def validate_no_new_plugin_manager_errors(ssh_connection: SSHConnection, since_timestamp: str) -> None:
    """Validate that the PluginManager did not log errors since a timestamp.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        since_timestamp (str): Controller time to start from, from DateKeywords.get_current_datetime().
    """
    validate_equals(count_plugin_manager_errors(ssh_connection, since_timestamp), 0, f"No PluginManager errors were logged in sysinv.log since {since_timestamp}")


def get_missing_applied_apps(ssh_connection: SSHConnection, expected_applied_apps: list[str]) -> list[str]:
    """Get the expected applications that are no longer in the applied state.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        expected_applied_apps (list[str]): Applications expected to be applied.

    Returns:
        list[str]: Applications from the expected list that are not applied.
    """
    applied_apps = SystemApplicationListKeywords(ssh_connection).get_applied_app_names()
    return [app_name for app_name in expected_applied_apps if app_name not in applied_apps]


def upload_app(ssh_connection: SSHConnection, app_name: str) -> None:
    """Upload an application tarball from the platform applications directory.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        app_name (str): Application name.
    """
    base_path = ConfigurationManager.get_app_config().get_base_application_path()
    upload_input = SystemApplicationUploadInput()
    upload_input.set_app_name(app_name)
    upload_input.set_tar_file_path(f"{base_path}{app_name}*.tgz")
    SystemApplicationUploadKeywords(ssh_connection).system_application_upload(upload_input, timeout=APP_OPERATION_TIMEOUT_SECONDS, polling_sleep_time=POLLING_SLEEP_TIME_SECONDS)


def apply_app(ssh_connection: SSHConnection, app_name: str) -> None:
    """Apply an application and wait until it is applied.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        app_name (str): Application name.
    """
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_name, timeout=APP_OPERATION_TIMEOUT_SECONDS, polling_sleep_time=POLLING_SLEEP_TIME_SECONDS)


def remove_and_delete_app(ssh_connection: SSHConnection, app_name: str) -> None:
    """Remove and delete an application if it is present.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        app_name (str): Application name.
    """
    SystemApplicationRemoveKeywords(ssh_connection).cleanup_app_if_present(app_name, force_removal=True, force_deletion=True, timeout_in_seconds=APP_OPERATION_TIMEOUT_SECONDS)


def prepare_test_app(request: FixtureRequest, ssh_connection: SSHConnection, app_name: str) -> None:
    """Start from a clean state for an application and register its restoration.

    The application is removed and deleted if present. During teardown the application is
    removed again and, if it was applied before the test, uploaded and applied back.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.
        ssh_connection (SSHConnection): SSH connection to the active controller.
        app_name (str): Application name.
    """
    was_applied = app_name in SystemApplicationListKeywords(ssh_connection).get_applied_app_names()

    def cleanup() -> None:
        """Restore the initial state of the application."""
        get_logger().log_teardown_step(f"Cleaning up {app_name}")
        remove_and_delete_app(ssh_connection, app_name)
        if was_applied:
            get_logger().log_teardown_step(f"Restoring {app_name} to applied state")
            upload_app(ssh_connection, app_name)
            apply_app(ssh_connection, app_name)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step(f"Ensure {app_name} is not present")
    remove_and_delete_app(ssh_connection, app_name)


def restore_rook_ceph_tarballs(ssh_connection: SSHConnection, original_version: str, rollback_tarball_name: str) -> None:
    """Restore the rook-ceph tarballs and version changed by the app update test.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        original_version (str): rook-ceph version present before the test.
        rollback_tarball_name (str): File name of the rollback tarball used by the test.
    """
    app_config = ConfigurationManager.get_app_config()
    base_path = app_config.get_base_application_path()
    rook_ceph_name = app_config.get_rook_ceph_app_name()
    original_tarball_name = f"{rook_ceph_name}-{original_version}.tgz"
    file_keywords = FileKeywords(ssh_connection)

    if not file_keywords.file_exists(f"{base_path}{original_tarball_name}"):
        file_keywords.move_file(f"{HOME_PATH}{original_tarball_name}", base_path, sudo=True)
    if file_keywords.file_exists(f"{base_path}{rollback_tarball_name}"):
        file_keywords.delete_file(f"{base_path}{rollback_tarball_name}")
    if file_keywords.file_exists(f"{HOME_PATH}{rollback_tarball_name}"):
        file_keywords.delete_file(f"{HOME_PATH}{rollback_tarball_name}")

    if SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name) != original_version:
        get_logger().log_teardown_step(f"Updating rook-ceph back to {original_version}")
        update_input = SystemApplicationUpdateInput()
        update_input.set_app_name(rook_ceph_name)
        update_input.set_tar_file_path(f"{base_path}{original_tarball_name}")
        update_input.set_timeout_in_seconds(ROOK_CEPH_OPERATION_TIMEOUT_SECONDS)
        SystemApplicationUpdateKeywords(ssh_connection).system_application_update(update_input)


def update_rook_ceph(ssh_connection: SSHConnection, tarball_path: str) -> None:
    """Update rook-ceph with a tarball and wait until it is applied.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        tarball_path (str): Absolute path of the application tarball on the controller.
    """
    update_input = SystemApplicationUpdateInput()
    update_input.set_app_name(ConfigurationManager.get_app_config().get_rook_ceph_app_name())
    update_input.set_tar_file_path(tarball_path)
    update_input.set_timeout_in_seconds(ROOK_CEPH_OPERATION_TIMEOUT_SECONDS)
    SystemApplicationUpdateKeywords(ssh_connection).system_application_update(update_input)


@mark.p2
def test_plugin_manager_discovery_on_conductor_restart(request: FixtureRequest) -> None:
    """Verify the PluginManager discovers all plugin namespaces when sysinv-conductor starts.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Record the controller time to search sysinv.log from.
        - Restart the sysinv-conductor service and wait until it is enabled.
        - Verify a new PluginManager discovery message is logged.
        - Verify the helm, kustomize and lifecycle plugin namespaces are enumerated.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    log_grep_keywords = LogGrepKeywords(ssh_connection)
    sm_keywords = SMKeywords(ssh_connection)

    def cleanup() -> None:
        """Make sure sysinv-conductor is enabled when the test ends."""
        get_logger().log_teardown_step("Ensure sysinv-conductor is enabled")
        validate_equals(sm_keywords.wait_for_service_enabled(SYSINV_CONDUCTOR_SERVICE, restart_timeout=SYSINV_CONDUCTOR_RESTART_TIMEOUT_SECONDS), True, "sysinv-conductor is enabled at teardown")

    request.addfinalizer(cleanup)

    get_logger().log_test_case_step("Recording the controller time to search sysinv.log from")
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step("Restarting sysinv-conductor")
    sm_keywords.sm_restart(SYSINV_CONDUCTOR_SERVICE)
    validate_equals(sm_keywords.wait_for_service_enabled(SYSINV_CONDUCTOR_SERVICE, restart_timeout=SYSINV_CONDUCTOR_RESTART_TIMEOUT_SECONDS), True, "sysinv-conductor is enabled after restart")

    get_logger().log_test_case_step("Verifying a new PluginManager discovery message is logged")
    validate_greater_than_with_retry(
        lambda: log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, DISCOVERY_COMPLETED_PATTERN),
        0,
        "PluginManager logged a new discovery message after the restart",
        timeout=SYSINV_CONDUCTOR_RESTART_TIMEOUT_SECONDS,
        polling_sleep_time=10,
    )

    get_logger().log_test_case_step("Verifying the helm, kustomize and lifecycle namespaces are enumerated")
    discovery_message = log_grep_keywords.grep_log_for_errors(SYSINV_LOG_PATH, DISCOVERY_COMPLETED_PATTERN, tail=1)
    for namespace in PLUGIN_NAMESPACES:
        validate_str_contains(discovery_message, namespace, f"Namespace {namespace} was enumerated by the PluginManager")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
@mark.lab_has_standby_controller
def test_host_lock_unlock_with_plugin_infrastructure(request: FixtureRequest) -> None:
    """Verify the plugin infrastructure does not block host lock and unlock.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Record the applied applications and the controller time to search sysinv.log from.
        - Select a worker, or the standby controller when there is no worker.
        - Lock the host.
        - Unlock the host.
        - Verify all applications return to a stable state and the applied applications are unchanged.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    system_host_lock_keywords = SystemHostLockKeywords(ssh_connection)

    get_logger().log_test_case_step("Recording the applied applications and the controller time")
    initial_applied_apps = SystemApplicationListKeywords(ssh_connection).get_applied_app_names()
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step("Selecting the host to lock")
    system_host_list_keywords = SystemHostListKeywords(ssh_connection)
    # On AIO systems the controllers also have the worker subfunction, so only pure workers are used.
    workers = [host for host in system_host_list_keywords.get_workers() if host.get_personality() == "worker"]
    target_host = workers[0].get_host_name() if workers else system_host_list_keywords.get_standby_controller().get_host_name()
    get_logger().log_info(f"Selected host: {target_host}")

    def cleanup() -> None:
        """Make sure the selected host is unlocked when the test ends."""
        get_logger().log_teardown_step(f"Ensure {target_host} is unlocked")
        system_host_lock_keywords.ensure_host_unlocked(target_host)

    request.addfinalizer(cleanup)

    get_logger().log_test_case_step(f"Locking {target_host}")
    validate_equals(system_host_lock_keywords.lock_host(target_host), True, f"{target_host} locked successfully")

    get_logger().log_test_case_step(f"Unlocking {target_host}")
    validate_equals(system_host_lock_keywords.unlock_host(target_host), True, f"{target_host} unlocked successfully")

    get_logger().log_test_case_step("Verifying the applications are stable and unchanged")
    SystemApplicationListKeywords(ssh_connection).validate_all_apps_status([SystemApplicationStatusEnum.APPLIED.value, SystemApplicationStatusEnum.UPLOADED.value], timeout=ROOK_CEPH_OPERATION_TIMEOUT_SECONDS)
    validate_equals(get_missing_applied_apps(ssh_connection, initial_applied_apps), [], "Applications applied before the lock are still applied")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
def test_app_upload_apply_enables_plugins(request: FixtureRequest) -> None:
    """Verify upload installs and enables the application plugins and apply keeps them enabled.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Remove the reference application if it is present.
        - Record the controller time to search sysinv.log from.
        - Upload the reference application.
        - Verify the plugin directory of the application was installed.
        - Verify the plugins are enabled and point to the installed plugin directory.
        - Verify the PluginManager loaded the plugins from the installed plugin directory.
        - Apply the reference application.
        - Verify the plugins are still enabled after apply.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    plugin_keywords = SystemApplicationPluginKeywords(ssh_connection)
    log_grep_keywords = LogGrepKeywords(ssh_connection)
    prepare_test_app(request, ssh_connection, LIFECYCLE_APP_NAME)

    get_logger().log_test_case_step("Recording the controller time to search sysinv.log from")
    app_plugin_path_fragment = f"/{LIFECYCLE_APP_NAME}/"
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step(f"Uploading {LIFECYCLE_APP_NAME}")
    upload_app(ssh_connection, LIFECYCLE_APP_NAME)
    app_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(LIFECYCLE_APP_NAME)

    get_logger().log_test_case_step("Verifying the plugin directory was installed on upload")
    plugin_directories = plugin_keywords.get_plugin_directories(LIFECYCLE_APP_NAME, app_version)
    validate_equals(len(plugin_directories), 1, "One plugin directory was installed for the application")

    get_logger().log_test_case_step("Verifying the plugins were enabled on upload")
    validate_equals(plugin_keywords.is_pth_file_present(LIFECYCLE_APP_NAME, app_version), True, "Plugins are enabled after upload")
    validate_equals(plugin_keywords.get_pth_file_content(LIFECYCLE_APP_NAME, app_version), plugin_directories[0], "The enabled plugin path is the installed plugin directory")
    validate_greater_than(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, PLUGINS_LOADED_FROM_PATH_PATTERN, app_plugin_path_fragment), 0, "PluginManager loaded the plugins of the application")

    get_logger().log_test_case_step(f"Applying {LIFECYCLE_APP_NAME}")
    apply_app(ssh_connection, LIFECYCLE_APP_NAME)

    get_logger().log_test_case_step("Verifying the plugins are still enabled after apply")
    validate_equals(plugin_keywords.is_pth_file_present(LIFECYCLE_APP_NAME, app_version), True, "Plugins are enabled after apply")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
@mark.lab_has_rook_ceph
def test_rook_ceph_reapply_with_plugin_infrastructure() -> None:
    """Verify rook-ceph can be re-applied through the PluginManager.

    Test Steps:
        - Verify rook-ceph is applied and its plugins are enabled.
        - Record the controller time to search sysinv.log from.
        - Re-apply rook-ceph and wait until it is applied.
        - Verify the rook-ceph plugins are still enabled.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    plugin_keywords = SystemApplicationPluginKeywords(ssh_connection)
    rook_ceph_name = ConfigurationManager.get_app_config().get_rook_ceph_app_name()

    get_logger().log_test_case_step("Verifying rook-ceph is applied and its plugins are enabled")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(rook_ceph_name, SystemApplicationStatusEnum.APPLIED.value)
    app_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name)
    validate_equals(plugin_keywords.is_pth_file_present(rook_ceph_name, app_version), True, "rook-ceph plugins are enabled before the re-apply")
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step("Re-applying rook-ceph")
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(rook_ceph_name, timeout=ROOK_CEPH_OPERATION_TIMEOUT_SECONDS)

    get_logger().log_test_case_step("Verifying rook-ceph plugins are still enabled")
    validate_equals(SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name), app_version, "rook-ceph version is unchanged after the re-apply")
    validate_equals(plugin_keywords.is_pth_file_present(rook_ceph_name, app_version), True, "rook-ceph plugins are enabled after the re-apply")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
@mark.lab_has_rook_ceph
def test_app_update_switches_plugin_directory(request: FixtureRequest) -> None:
    """Verify an application update replaces the old plugin directory with the new one.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Verify rook-ceph is applied and record its version and the controller time.
        - Make the rollback tarball the only rook-ceph tarball in the applications directory.
        - Update rook-ceph to the rollback version.
        - Verify the old plugin directory was removed and only the new plugins are enabled.
        - Restore the original tarball and update rook-ceph back to the original version.
        - Verify the rollback plugin directory was removed and only the original plugins are enabled.
        - Verify the plugin directory enabled for the original version was loaded by the PluginManager.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    plugin_keywords = SystemApplicationPluginKeywords(ssh_connection)
    log_grep_keywords = LogGrepKeywords(ssh_connection)
    file_keywords = FileKeywords(ssh_connection)
    app_config = ConfigurationManager.get_app_config()
    base_path = app_config.get_base_application_path()
    rook_ceph_name = app_config.get_rook_ceph_app_name()
    rollback_tarball_path = app_config.get_rook_ceph_app_tarball()
    rollback_tarball_name = rollback_tarball_path.split("/")[-1]

    get_logger().log_test_case_step("Verifying rook-ceph is applied and recording its version and the controller time")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(rook_ceph_name, SystemApplicationStatusEnum.APPLIED.value)
    original_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name)
    original_tarball_name = f"{rook_ceph_name}-{original_version}.tgz"
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    request.addfinalizer(lambda: restore_rook_ceph_tarballs(ssh_connection, original_version, rollback_tarball_name))

    get_logger().log_test_case_step("Making the rollback tarball the only rook-ceph tarball in the applications directory")
    file_keywords.upload_file(rollback_tarball_path, f"{HOME_PATH}{rollback_tarball_name}")
    MountKeywords(ssh_connection).remount_read_write("/usr")
    file_keywords.move_file(f"{base_path}{original_tarball_name}", HOME_PATH, sudo=True)
    file_keywords.move_file(f"{HOME_PATH}{rollback_tarball_name}", base_path, sudo=True)

    get_logger().log_test_case_step("Updating rook-ceph to the rollback version")
    update_rook_ceph(ssh_connection, f"{base_path}{rollback_tarball_name}")
    rollback_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name)
    validate_not_equals(rollback_version, original_version, "rook-ceph version changed after the update")

    get_logger().log_test_case_step("Verifying the old plugin directory was removed and the new plugins are enabled")
    validate_equals(plugin_keywords.get_plugin_directories(rook_ceph_name, original_version), [], "Plugin directory of the replaced version was removed")
    validate_equals(plugin_keywords.is_pth_file_present(rook_ceph_name, original_version), False, "Plugins of the replaced version are disabled")
    rollback_plugin_directories = plugin_keywords.get_plugin_directories(rook_ceph_name, rollback_version)
    validate_equals(len(rollback_plugin_directories), 1, "Plugin directory of the new version exists")
    validate_equals(plugin_keywords.get_pth_file_content(rook_ceph_name, rollback_version), rollback_plugin_directories[0], "Plugins of the new version are enabled")

    get_logger().log_test_case_step("Restoring the original tarball and updating rook-ceph back to the original version")
    file_keywords.delete_file(f"{base_path}{rollback_tarball_name}")
    file_keywords.move_file(f"{HOME_PATH}{original_tarball_name}", base_path, sudo=True)
    update_rook_ceph(ssh_connection, f"{base_path}{original_tarball_name}")
    validate_equals(SystemApplicationShowKeywords(ssh_connection).get_app_version(rook_ceph_name), original_version, "rook-ceph version is back to the original version")

    get_logger().log_test_case_step("Verifying the rollback plugin directory was removed and the original plugins are enabled")
    validate_equals(plugin_keywords.get_plugin_directories(rook_ceph_name, rollback_version), [], "Plugin directory of the replaced version was removed")
    validate_equals(plugin_keywords.is_pth_file_present(rook_ceph_name, rollback_version), False, "Plugins of the replaced version are disabled")
    original_plugin_directories = plugin_keywords.get_plugin_directories(rook_ceph_name, original_version)
    validate_equals(len(original_plugin_directories), 1, "Plugin directory of the original version exists")
    validate_equals(plugin_keywords.get_pth_file_content(rook_ceph_name, original_version), original_plugin_directories[0], "Plugins of the original version are enabled")

    get_logger().log_test_case_step("Verifying the PluginManager loaded the plugins of the original version")
    original_plugin_path_fragment = f"/{rook_ceph_name}/{original_version}/plugins"
    validate_greater_than(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, PLUGIN_LOADED_FROM_PATH_PATTERN, original_plugin_path_fragment), 0, "PluginManager loaded plugins from the original version plugin directory")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
def test_app_remove_delete_cleans_up_plugins(request: FixtureRequest) -> None:
    """Verify remove keeps the application plugins and delete disables and removes them.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Upload and apply the reference application.
        - Record the controller time to search sysinv.log from.
        - Remove the reference application.
        - Verify the plugins are still enabled while the application is uploaded.
        - Delete the reference application.
        - Verify the plugins were disabled and the plugin directory was removed.
        - Verify the PluginManager logged the deactivation and the directory removal.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    plugin_keywords = SystemApplicationPluginKeywords(ssh_connection)
    log_grep_keywords = LogGrepKeywords(ssh_connection)
    prepare_test_app(request, ssh_connection, LIFECYCLE_APP_NAME)

    get_logger().log_test_case_step(f"Uploading and applying {LIFECYCLE_APP_NAME}")
    upload_app(ssh_connection, LIFECYCLE_APP_NAME)
    app_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(LIFECYCLE_APP_NAME)
    apply_app(ssh_connection, LIFECYCLE_APP_NAME)
    validate_equals(plugin_keywords.is_pth_file_present(LIFECYCLE_APP_NAME, app_version), True, "Plugins are enabled before the removal")

    get_logger().log_test_case_step("Recording the controller time to search sysinv.log from")
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step(f"Removing {LIFECYCLE_APP_NAME}")
    remove_input = SystemApplicationRemoveInput()
    remove_input.set_app_name(LIFECYCLE_APP_NAME)
    remove_input.set_force_removal(True)
    remove_input.set_timeout_in_seconds(APP_OPERATION_TIMEOUT_SECONDS)
    SystemApplicationRemoveKeywords(ssh_connection).system_application_remove(remove_input)

    get_logger().log_test_case_step("Verifying the plugins are still enabled while the application is uploaded")
    validate_equals(plugin_keywords.is_pth_file_present(LIFECYCLE_APP_NAME, app_version), True, "Plugins are enabled after the removal")

    get_logger().log_test_case_step(f"Deleting {LIFECYCLE_APP_NAME}")
    delete_input = SystemApplicationDeleteInput()
    delete_input.set_app_name(LIFECYCLE_APP_NAME)
    SystemApplicationDeleteKeywords(ssh_connection).get_system_application_delete(delete_input)

    get_logger().log_test_case_step("Verifying the plugins were disabled and the plugin directory was removed")
    validate_equals(plugin_keywords.is_pth_file_present(LIFECYCLE_APP_NAME, app_version), False, "Plugins are disabled after the deletion")
    validate_equals(plugin_keywords.get_plugin_directories(LIFECYCLE_APP_NAME, app_version), [], "Plugin directory was removed after the deletion")

    get_logger().log_test_case_step("Verifying the PluginManager logged the deactivation and the directory removal")
    validate_greater_than(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, PLUGIN_DISABLED_PATTERN), 0, "PluginManager logged the plugin disablement")
    validate_greater_than(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, PLUGIN_DEACTIVATED_PATTERN), 0, "PluginManager logged the plugin deactivation")
    validate_greater_than(log_grep_keywords.count_pattern_occurrences_since(SYSINV_LOG_PATH, test_start_time, PLUGIN_DIRECTORY_REMOVED_PATTERN), 0, "PluginManager logged the plugin directory removal")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)


@mark.p2
def test_new_app_lifecycle_alongside_existing_apps(request: FixtureRequest) -> None:
    """Verify a new application can be uploaded and applied alongside the existing ones.

    Run this test on a system that was recently upgraded to validate that the framework
    manages both migrated applications and new applications.

    Args:
        request (FixtureRequest): Pytest fixture request for finalizer registration.

    Test Steps:
        - Record the applications that are applied and the controller time.
        - Upload and apply a new application.
        - Verify the plugins of the new application are enabled.
        - Verify the applications applied before the test are still applied.
        - Verify no new PluginManager errors are logged.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    plugin_keywords = SystemApplicationPluginKeywords(ssh_connection)
    prepare_test_app(request, ssh_connection, NEW_APP_NAME)

    get_logger().log_test_case_step("Recording the applied applications and the controller time")
    initial_applied_apps = SystemApplicationListKeywords(ssh_connection).get_applied_app_names()
    test_start_time = DateKeywords(ssh_connection).get_current_datetime()

    get_logger().log_test_case_step(f"Uploading and applying {NEW_APP_NAME}")
    upload_app(ssh_connection, NEW_APP_NAME)
    app_version = SystemApplicationShowKeywords(ssh_connection).get_app_version(NEW_APP_NAME)
    apply_app(ssh_connection, NEW_APP_NAME)

    get_logger().log_test_case_step("Verifying the plugins of the new application are enabled")
    validate_equals(plugin_keywords.is_pth_file_present(NEW_APP_NAME, app_version), True, "Plugins of the new application are enabled")

    get_logger().log_test_case_step("Verifying the previously applied applications are still applied")
    validate_equals(get_missing_applied_apps(ssh_connection, initial_applied_apps), [], "Applications applied before the test are still applied")

    get_logger().log_test_case_step("Verifying no new PluginManager errors were logged")
    validate_no_new_plugin_manager_errors(ssh_connection, test_start_time)
