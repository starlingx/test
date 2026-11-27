"""DC subcloud playbook subprocess timeout tests.

dcmanager runs its subcloud operations as ansible-playbook subprocesses bounded by a
timeout derived from the 'playbook_timeout' option of dcmanager.conf (default 3600s).
For every covered operation this module verifies two paths:

    - Happy path: the playbook completes within its timeout, the operation reaches its
      success state, the playbook was started with the expected timeout and
      'dcmanager subcloud errors' reports nothing.
    - Timeout path: playbook_timeout is lowered so the playbook is forced to exceed it.
      The test asserts the playbook process and all its descendants are killed, the
      subcloud lands in the operation's failed state, 'dcmanager subcloud errors' lists
      the timeout, and dcmanager-manager stays healthy (same process IDs, no swact, SM
      enabled-active, CLI answering) so no restart or swact is needed to recover.

Lowering playbook_timeout is preferred over injecting slow tasks because it is
deterministic and leaves the shipped playbooks untouched. Operations that derive their
own timeout from it are driven by the same option:

    ================  ==========================  =====================
    Operation         Timeout used by dcmanager   Failed state
    ================  ==========================  =====================
    Backup create     playbook_timeout            backup_status failed
    Backup delete     playbook_timeout / 12       backup_status delete-failed
    Restore           playbook_timeout * 1.5      deploy_status restore-failed
                      + 600 (restore_timeout
                      + 600)
    Rehome            playbook_timeout            deploy_status rehome-failed
    Enroll            playbook_timeout            deploy_status enroll-failed
    Prestage          playbook_timeout            prestage_status failed
    ================  ==========================  =====================

Operations not covered here: onsite restore, network update, bootstrap, configure and
install (see the coverage notes shipped with the suite for the reason of each).

Prerequisites:
    - System controller accessible (--lab_config_file).
    - A lab that tolerates subclouds being left in a failed state. Every timeout test
      registers a recovery step, but it is only best-effort.
    - Each operation needs its own baseline: an online simplex subcloud running N for
      backup, restore and prestage; a secondary system controller for rehome; a
      factory-installed, not yet enrolled subcloud for enroll. The two enroll tests
      each consume that baseline, so the factory state must be restored between them.
    - Run these tests one at a time against a lab: the process check matches the
      playbook by name and assumes no other run of the same playbook is in flight.

Run with:
    pytest starlingx/testcases/cloud_platform/regression/dc/playbook_timeout/test_subcloud_playbook_timeout.py \
        --lab_config_file=<LAB_CONFIG> -v

Markers:
    - @mark.subcloud_lab_is_simplex: topology gating
    - @mark.lab_has_subcloud: requires at least one subcloud
    - @mark.lab_has_secondary_system_controller: required by rehome
"""

from pytest import FixtureRequest, fail, mark

from config.configuration_manager import ConfigurationManager
from config.lab.objects.lab_type_enum import LabTypeEnum
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_str_contains
from keywords.cloud_platform.dcmanager.dcmanager_playbook_timeout_keywords import DcManagerPlaybookTimeoutKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_backup_keywords import DcManagerSubcloudBackupKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_delete_keywords import DcManagerSubcloudDeleteKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_prestage import DcmanagerSubcloudPrestage
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_show_keywords import DcManagerSubcloudShowKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_state_watcher_keywords import DcManagerSubcloudStateWatcherKeywords
from keywords.cloud_platform.dcmanager.enroll_utils import validate_factory_install_complete
from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_list_backup_enum import DcManagerSubcloudListBackupEnum
from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_list_deploy_enum import DcManagerSubcloudListDeployEnum
from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_list_object import DcManagerSubcloudListObject
from keywords.cloud_platform.dcmanager.objects.dcmanger_subcloud_list_availability_enum import DcManagerSubcloudListAvailabilityEnum
from keywords.cloud_platform.dcmanager.objects.dcmanger_subcloud_list_management_enum import DcManagerSubcloudListManagementEnum
from keywords.cloud_platform.dcmanager.objects.playbook_timeout_baseline_object import PlaybookTimeoutBaselineObject
from keywords.cloud_platform.dcmanager.rehoming_utils import perform_rehome_operation, rehome_operation_cleanup, sync_deployment_assets_between_system_controllers, verify_software_release
from keywords.cloud_platform.dcmanager.subcloud_picker_keywords import SubcloudPickerKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManagerClass
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords

# Playbook file names, matched against the ansible-playbook command line.
BACKUP_CREATE_PLAYBOOK = "create_subcloud_backup.yml"
BACKUP_DELETE_PLAYBOOK = "delete_subcloud_backup.yml"
RESTORE_PLAYBOOK = "restore_subcloud_backup.yml"
REHOME_PLAYBOOK = "rehome_subcloud.yml"
ENROLL_PLAYBOOK = "enroll_subcloud.yml"
PRESTAGE_PLAYBOOK = "prestage_sw_packages.yml"

# Stage dcmanager reports in 'Timeout occurred while <stage> subcloud <name>'.
BACKUP_CREATE_STAGE = "backing-up"
BACKUP_DELETE_STAGE = "deleting-backup"
RESTORE_STAGE = "restoring"
REHOME_STAGE = "rehoming"
ENROLL_STAGE = "enrolling"
PRESTAGE_STAGE = "prestaging"

# Error the dcmanager CLI prints when the synchronous delete playbook fails or times out.
BACKUP_DELETE_CLI_ERROR = "Unable to delete backup"

# playbook_timeout values (seconds) induced per operation. Each is well below the
# normal duration of its playbook, so the timeout is hit deterministically, and long
# enough for the playbook to be observed running.
BACKUP_CREATE_INDUCED_TIMEOUT = 30
BACKUP_DELETE_INDUCED_TIMEOUT = 24
RESTORE_INDUCED_TIMEOUT = 40
REHOME_INDUCED_TIMEOUT = 30
ENROLL_INDUCED_TIMEOUT = 60
PRESTAGE_INDUCED_TIMEOUT = 30

# How dcmanager derives the timeout of operations that do not use playbook_timeout as is.
BACKUP_DELETE_TIMEOUT_DIVISOR = 12
# Restore: restore_timeout defaults to playbook_timeout * 1.5 and the playbook subprocess
# gets restore_timeout + 600s, so the wrapper playbook can finish after the nested restore.
RESTORE_TIMEOUT_MULTIPLIER = 1.5
RESTORE_SUBPROCESS_EXTRA_SECONDS = 600

# Polling and waiting limits (seconds).
BACKUP_FAILURE_TIMEOUT = 300
BACKUP_FAILURE_POLLING = 5
BACKUP_DELETE_FAILURE_TIMEOUT = 120
BACKUP_DELETE_FAILURE_POLLING = 2
# Added to the restore playbook timeout to wait for the restore-failed state.
RESTORE_FAILURE_MARGIN = 300
RESTORE_FAILURE_POLLING = 5
PRESTAGE_FAILURE_TIMEOUT = 300
PRESTAGE_FAILURE_POLLING = 5
SUBCLOUD_ONLINE_TIMEOUT = 900
SUBCLOUD_ONLINE_POLLING = 30
# Availability values seen while a subcloud reboots and comes back after enroll or restore.
SUBCLOUD_AVAILABILITY_IN_PROGRESS_STATES = [DcManagerSubcloudListAvailabilityEnum.OFFLINE.value, DcManagerSubcloudListAvailabilityEnum.DEGRADED.value]
MANAGE_TIMEOUT = 60
UNMANAGE_TIMEOUT = 30
# How long the recovery of a failed rehome waits for the subcloud to come back online on the origin.
REHOME_RECOVERY_ONLINE_TIMEOUT = 300
REHOME_RECOVERY_ONLINE_POLLING = 10

# Remote file where the playbook process tree is recorded while the operation runs.
RECORD_FILE_TEMPLATE = "/tmp/playbook_timeout_pids_{subcloud_name}"

# --- Setup Helpers ---


def _get_subcloud_password(subcloud_name: str) -> str:
    """Get the sysadmin password of a subcloud from the lab configuration.

    Args:
        subcloud_name (str): Name of the subcloud.

    Returns:
        str: The subcloud sysadmin password.
    """
    return ConfigurationManager.get_lab_config().get_subcloud(subcloud_name).get_admin_credentials().get_password()


def _get_subcloud_software_version(system_controller_ssh: SSHConnection, subcloud_name: str) -> str:
    """Get the software version dcmanager reports for a subcloud.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that owns the subcloud.
        subcloud_name (str): Name of the subcloud.

    Returns:
        str: The software version of the subcloud.
    """
    return DcManagerSubcloudShowKeywords(system_controller_ssh).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_software_version()


def _get_destination_system_controller_ssh(origin_ssh: SSHConnection) -> SSHConnection:
    """Get the SSH connection of the system controller a subcloud is rehomed to.

    Args:
        origin_ssh (SSHConnection): SSH connection to the system controller that currently owns the subcloud.

    Returns:
        SSHConnection: SSH connection to the other system controller.
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh()
    # Compare by host IP, not object identity
    return secondary_ssh if origin_ssh.host == primary_ssh.host else primary_ssh


def _induce_playbook_timeout(request: FixtureRequest, system_controller_ssh: SSHConnection, timeout_seconds: int) -> None:
    """Lower playbook_timeout for the test and register its restoration.

    The restoration is registered before the change is made, so it still runs when the
    change itself fails halfway. Register the recovery of the subcloud BEFORE calling
    this: finalizers run in reverse order, so the original timeout is back in place
    before the recovery starts its own playbooks.

    Args:
        request (FixtureRequest): The pytest request used to register the teardown.
        system_controller_ssh (SSHConnection): SSH connection to the system controller that runs the operation.
        timeout_seconds (int): The playbook_timeout to induce, in seconds.
    """
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    original_timeout = timeout_keywords.get_configured_playbook_timeout()

    def restore_original_timeout() -> None:
        """Restore the playbook_timeout the lab had before the test."""
        get_logger().log_teardown_step("Restore the original playbook_timeout")
        timeout_keywords.restore_playbook_timeout(original_timeout)

    request.addfinalizer(restore_original_timeout)
    get_logger().log_setup_step(f"Lower playbook_timeout to {timeout_seconds}s")
    timeout_keywords.apply_induced_playbook_timeout(timeout_seconds)


def _start_playbook_recorder(request: FixtureRequest, system_controller_ssh: SSHConnection, playbook_name: str, record_file: str) -> None:
    """Start recording the playbook process tree and register the recorder teardown.

    Args:
        request (FixtureRequest): The pytest request used to register the teardown.
        system_controller_ssh (SSHConnection): SSH connection to the system controller that runs the operation.
        playbook_name (str): File name of the playbook to follow.
        record_file (str): Remote file that accumulates the recorded PIDs.
    """
    pgrep_keywords = PgrepKeywords(system_controller_ssh)

    def stop_recorder() -> None:
        """Stop the recorder and delete its files."""
        get_logger().log_teardown_step("Stop the playbook process recorder")
        pgrep_keywords.stop_background_process_tree_recorder(record_file)

    request.addfinalizer(stop_recorder)
    get_logger().log_setup_step(f"Record the process tree of {playbook_name}")
    pgrep_keywords.start_background_process_tree_recorder(playbook_name, record_file)


def _wait_for_subcloud_online(system_controller_ssh: SSHConnection, subcloud_name: str) -> None:
    """Wait for a subcloud to be online, allowing for the reboot that follows enroll and restore.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that owns the subcloud.
        subcloud_name (str): Name of the subcloud.
    """
    DcManagerSubcloudStateWatcherKeywords(system_controller_ssh).watch_single_subcloud(
        subcloud_name=subcloud_name,
        field_to_watch="availability",
        in_progress_states=SUBCLOUD_AVAILABILITY_IN_PROGRESS_STATES,
        complete_state=DcManagerSubcloudListAvailabilityEnum.ONLINE.value,
        timeout=SUBCLOUD_ONLINE_TIMEOUT,
        polling_interval=SUBCLOUD_ONLINE_POLLING,
    )


def _get_management_status(system_controller_ssh: SSHConnection, subcloud_name: str) -> str:
    """Get the management status dcmanager reports for a subcloud.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that owns the subcloud.
        subcloud_name (str): Name of the subcloud.

    Returns:
        str: The management status, for example 'managed' or 'unmanaged'.
    """
    subcloud: DcManagerSubcloudListObject = DcManagerSubcloudListKeywords(system_controller_ssh).get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name)
    return subcloud.get_management()


def _is_subcloud_in_list(system_controller_ssh: SSHConnection, subcloud_name: str) -> bool:
    """Check whether a system controller has a record of a subcloud.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller.
        subcloud_name (str): Name of the subcloud.

    Returns:
        bool: True if 'dcmanager subcloud list' shows the subcloud.
    """
    return DcManagerSubcloudListKeywords(system_controller_ssh).get_dcmanager_subcloud_list().is_subcloud_in_output(subcloud_name)


def _get_subcloud_state(system_controller_ssh: SSHConnection, subcloud_name: str) -> str:
    """Describe the state a system controller reports for a subcloud, for error messages.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller.
        subcloud_name (str): Name of the subcloud.

    Returns:
        str: The management, availability and deploy status, or 'no record'.
    """
    if not _is_subcloud_in_list(system_controller_ssh, subcloud_name):
        return "no record"
    subcloud: DcManagerSubcloudListObject = DcManagerSubcloudListKeywords(system_controller_ssh).get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name)
    return f"{subcloud.get_management()}/{subcloud.get_availability()}/{subcloud.get_deploy_status()}"


def _wait_for_subcloud_online_or_timeout(system_controller_ssh: SSHConnection, subcloud_name: str) -> bool:
    """Wait a bounded time for a subcloud to be online, without failing when it is not.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that has the subcloud record.
        subcloud_name (str): Name of the subcloud.

    Returns:
        bool: True if the subcloud became online within REHOME_RECOVERY_ONLINE_TIMEOUT.
    """
    list_keywords = DcManagerSubcloudListKeywords(system_controller_ssh)

    def get_availability() -> str:
        """Get the availability the system controller reports for the subcloud.

        Returns:
            str: The availability of the subcloud.
        """
        return list_keywords.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_availability()

    try:
        validate_equals_with_retry(get_availability, DcManagerSubcloudListAvailabilityEnum.ONLINE.value, f"{subcloud_name} is online on {system_controller_ssh.host}", timeout=REHOME_RECOVERY_ONLINE_TIMEOUT, polling_sleep_time=REHOME_RECOVERY_ONLINE_POLLING)
    except TimeoutError:
        return False
    return True


def _recover_after_failed_rehome(origin_ssh: SSHConnection, destination_ssh: SSHConnection, subcloud_name: str) -> None:
    """Hand a subcloud back to the origin system controller after a rehome that failed.

    Where the subcloud can go back depends on how far the rehome playbook got:
        - Stopped before it reconfigured the subcloud: the subcloud is online again on the
          origin and offline on the destination, so the failed record is deleted from the
          destination and the subcloud is managed on the origin.
        - Stopped after it reconfigured the subcloud for the destination (network,
          certificates or keystone data): the subcloud does not come back online on the
          origin, and dcmanager refuses to delete the destination record while it is
          online there. This cannot be undone automatically, so the teardown fails and
          reports the state left on both system controllers.

    Args:
        origin_ssh (SSHConnection): SSH connection to the system controller that owned the subcloud.
        destination_ssh (SSHConnection): SSH connection to the system controller the rehome targeted.
        subcloud_name (str): Name of the subcloud.
    """
    if not _is_subcloud_in_list(destination_ssh, subcloud_name):
        get_logger().log_info(f"The destination has no record of {subcloud_name}; it only needs to be managed on the origin")
        if _get_management_status(origin_ssh, subcloud_name) != DcManagerSubcloudListManagementEnum.MANAGED.value:
            DcManagerSubcloudManagerKeywords(origin_ssh).get_dcmanager_subcloud_manage(subcloud_name, timeout=MANAGE_TIMEOUT)
        return

    if _wait_for_subcloud_online_or_timeout(origin_ssh, subcloud_name):
        get_logger().log_info(f"{subcloud_name} is online on the origin: the rehome stopped before reconfiguring it")
        rehome_operation_cleanup(destination_ssh, origin_ssh, subcloud_name)
        return

    message_parts = [
        f"{subcloud_name} could not be handed back to the origin automatically.",
        f"Origin {origin_ssh.host}: {_get_subcloud_state(origin_ssh, subcloud_name)}.",
        f"Destination {destination_ssh.host}: {_get_subcloud_state(destination_ssh, subcloud_name)}.",
        "The rehome playbook most likely stopped after reconfiguring the subcloud for the destination;",
        "power the subcloud off, delete the destination record and rehome it again, or reinstall it.",
    ]
    fail(" ".join(message_parts))


def _get_restore_playbook_timeout(playbook_timeout_seconds: int) -> int:
    """Get the timeout dcmanager gives the restore playbook subprocess.

    Without a restore_timeout override, restore_timeout is playbook_timeout * 1.5 and
    the subprocess running the restore playbook is given restore_timeout + 600s.

    Args:
        playbook_timeout_seconds (int): The playbook_timeout dcmanager-manager runs with.

    Returns:
        int: The restore playbook subprocess timeout, in seconds.
    """
    return int(playbook_timeout_seconds * RESTORE_TIMEOUT_MULTIPLIER) + RESTORE_SUBPROCESS_EXTRA_SECONDS


# --- Validation Helpers ---


def _validate_timeout_handled(system_controller_ssh: SSHConnection, baseline: PlaybookTimeoutBaselineObject, subcloud_name: str, operation_stage: str, expected_playbook_timeout_seconds: int, record_file: str) -> None:
    """Validate everything expected to hold once a playbook timed out.

    Call it after the failed state of the subcloud was reached.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that ran the operation.
        baseline (PlaybookTimeoutBaselineObject): Snapshot taken before the operation.
        subcloud_name (str): Name of the subcloud.
        operation_stage (str): Stage dcmanager reports in the timeout message.
        expected_playbook_timeout_seconds (int): Timeout the playbook is expected to have been started with.
        record_file (str): Remote file holding the PIDs recorded while the playbook ran.
    """
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)

    get_logger().log_test_case_step("Validate the playbook process and its descendants were killed")
    recorded_pids = PgrepKeywords(system_controller_ssh).get_recorded_pids(record_file)
    timeout_keywords.validate_playbook_processes_killed(recorded_pids)

    get_logger().log_test_case_step("Validate the playbook was started with the induced timeout")
    timeout_keywords.validate_playbook_timeout_in_ansible_log(baseline, expected_playbook_timeout_seconds)

    get_logger().log_test_case_step("Validate dcmanager subcloud errors lists the timeout")
    timeout_keywords.validate_timeout_error_reported(subcloud_name, operation_stage)

    get_logger().log_test_case_step("Validate dcmanager-manager stayed healthy without a restart or swact")
    timeout_keywords.validate_dcmanager_manager_healthy(baseline)


def _validate_completed_without_timeout(system_controller_ssh: SSHConnection, baseline: PlaybookTimeoutBaselineObject, subcloud_name: str, expected_playbook_timeout_seconds: int) -> None:
    """Validate that an operation completed under its normal timeout and left no error behind.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the system controller that ran the operation.
        baseline (PlaybookTimeoutBaselineObject): Snapshot taken before the operation.
        subcloud_name (str): Name of the subcloud.
        expected_playbook_timeout_seconds (int): Timeout the playbook is expected to have been started with.
    """
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)

    get_logger().log_test_case_step("Validate the playbook was started with the normal timeout")
    timeout_keywords.validate_playbook_timeout_in_ansible_log(baseline, expected_playbook_timeout_seconds)

    get_logger().log_test_case_step("Validate dcmanager subcloud errors reports no error")
    timeout_keywords.validate_no_error_reported(subcloud_name)

    get_logger().log_test_case_step("Validate dcmanager-manager stayed healthy")
    timeout_keywords.validate_dcmanager_manager_healthy(baseline)


# --- Backup Create ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_create_playbook_completes_within_timeout(request: FixtureRequest):
    """Backup create completes under the normal playbook timeout.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud and snapshot the system controller

    Test Steps:
        1. Create a central backup and wait for it to complete
        2. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - Delete the central backup created by the test
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    expected_playbook_timeout = timeout_keywords.get_effective_playbook_timeout()
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Create a central backup of {subcloud_name}")
    backup_keywords.create_central_backup(subcloud_name)

    def delete_created_backup() -> None:
        """Delete the central backup created by the test."""
        get_logger().log_teardown_step(f"Delete the central backup of {subcloud_name}")
        backup_keywords.delete_central_backup(subcloud_name, release)

    request.addfinalizer(delete_created_backup)

    _validate_completed_without_timeout(system_controller_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_create_playbook_timeout_fails_backup(request: FixtureRequest):
    """Backup create hits the playbook timeout and fails cleanly.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Lower playbook_timeout and restart dcmanager-manager
        - Start recording the playbook process tree and snapshot the system controller

    Test Steps:
        1. Trigger a central backup without waiting for it
        2. Wait for the backup status to become failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout and restart dcmanager-manager
        - Create a fresh central backup to clear the failed backup status, then delete it
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)

    def recover_backup_status() -> None:
        """Clear the failed backup status with a successful backup, then delete that backup."""
        get_logger().log_teardown_step(f"Create a fresh central backup of {subcloud_name}")
        backup_keywords.create_central_backup(subcloud_name)
        get_logger().log_teardown_step(f"Delete the central backup of {subcloud_name}")
        backup_keywords.delete_central_backup(subcloud_name, release)

    request.addfinalizer(recover_backup_status)
    _induce_playbook_timeout(request, system_controller_ssh, BACKUP_CREATE_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, system_controller_ssh, BACKUP_CREATE_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(system_controller_ssh).capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Trigger a central backup of {subcloud_name} that exceeds playbook_timeout")
    backup_keywords.create_subcloud_backup(_get_subcloud_password(subcloud_name), system_controller_ssh, subcloud=subcloud_name, wait=False)

    get_logger().log_test_case_step("Wait for the backup to fail")
    backup_keywords.wait_for_backup_failure(system_controller_ssh, subcloud_name, check_interval=BACKUP_FAILURE_POLLING, timeout=BACKUP_FAILURE_TIMEOUT)

    _validate_timeout_handled(system_controller_ssh, baseline, subcloud_name, BACKUP_CREATE_STAGE, BACKUP_CREATE_INDUCED_TIMEOUT, record_file)


# --- Backup Delete ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_delete_playbook_completes_within_timeout(request: FixtureRequest):
    """Backup delete completes under its normal timeout (playbook_timeout / 12).

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Create a central backup to delete
        - Snapshot the system controller

    Test Steps:
        1. Delete the central backup and wait for it to be removed
        2. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - None
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    expected_playbook_timeout = int(timeout_keywords.get_effective_playbook_timeout() / BACKUP_DELETE_TIMEOUT_DIVISOR)

    get_logger().log_setup_step(f"Create the central backup of {subcloud_name} to delete")
    backup_keywords.create_central_backup(subcloud_name)
    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Delete the central backup of {subcloud_name}")
    backup_keywords.delete_central_backup(subcloud_name, release)

    _validate_completed_without_timeout(system_controller_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_delete_playbook_timeout_fails_delete(request: FixtureRequest):
    """Backup delete hits its playbook timeout and fails cleanly.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Create a central backup to delete
        - Lower playbook_timeout and restart dcmanager-manager
        - Start recording the playbook process tree and snapshot the system controller

    Test Steps:
        1. Trigger the deletion of the central backup; the delete is synchronous, so the command itself fails
        2. Validate the command reports the failed deletion and the backup status becomes delete-failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout and restart dcmanager-manager
        - Delete the backup left behind by the failed deletion
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)

    get_logger().log_setup_step(f"Create the central backup of {subcloud_name} to delete")
    backup_keywords.create_central_backup(subcloud_name)
    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)

    def delete_leftover_backup() -> None:
        """Delete the backup that survived the failed deletion."""
        get_logger().log_teardown_step(f"Delete the central backup left behind for {subcloud_name}")
        backup_keywords.delete_central_backup(subcloud_name, release)

    request.addfinalizer(delete_leftover_backup)
    _induce_playbook_timeout(request, system_controller_ssh, BACKUP_DELETE_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, system_controller_ssh, BACKUP_DELETE_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(system_controller_ssh).capture_baseline(subcloud_name)
    expected_playbook_timeout = int(BACKUP_DELETE_INDUCED_TIMEOUT / BACKUP_DELETE_TIMEOUT_DIVISOR)

    get_logger().log_test_case_step(f"Trigger the deletion of the central backup of {subcloud_name} that exceeds its timeout")
    delete_error_output = backup_keywords.delete_subcloud_backup_expect_fail(release, subcloud=subcloud_name)

    get_logger().log_test_case_step("Validate the delete command reports the failure and the backup status becomes delete-failed")
    validate_str_contains(delete_error_output, BACKUP_DELETE_CLI_ERROR, "The delete command reports the failed deletion")
    backup_keywords.wait_for_backup_status_complete(subcloud_name, DcManagerSubcloudListBackupEnum.DELETE_FAILED.value, check_interval=BACKUP_DELETE_FAILURE_POLLING, timeout=BACKUP_DELETE_FAILURE_TIMEOUT)

    _validate_timeout_handled(system_controller_ssh, baseline, subcloud_name, BACKUP_DELETE_STAGE, expected_playbook_timeout, record_file)


# --- Restore ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_restore_playbook_completes_within_timeout(request: FixtureRequest):
    """Restore completes under its normal timeout (playbook_timeout * 1.5 + 600).

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Create a central backup to restore from
        - Snapshot the system controller

    Test Steps:
        1. Restore the subcloud from its central backup and wait for it to complete
        2. Manage the restored subcloud
        3. Validate the subcloud cluster is healthy
        4. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - Delete the central backup created by the test
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    expected_playbook_timeout = _get_restore_playbook_timeout(timeout_keywords.get_effective_playbook_timeout())

    get_logger().log_setup_step(f"Create the central backup of {subcloud_name} to restore from")
    backup_keywords.create_central_backup(subcloud_name)

    def delete_created_backup() -> None:
        """Delete the central backup created by the test."""
        get_logger().log_teardown_step(f"Delete the central backup of {subcloud_name}")
        backup_keywords.delete_central_backup(subcloud_name, release)

    request.addfinalizer(delete_created_backup)
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Restore {subcloud_name} from its central backup")
    backup_keywords.restore_central_backup(subcloud_name, "N")

    get_logger().log_test_case_step(f"Manage {subcloud_name}")
    DcManagerSubcloudManagerKeywords(system_controller_ssh).get_dcmanager_subcloud_manage(subcloud_name, timeout=MANAGE_TIMEOUT)

    get_logger().log_test_case_step(f"Validate the cluster of {subcloud_name} is healthy")
    HealthKeywords(LabConnectionKeywords().get_subcloud_ssh(subcloud_name)).validate_healty_cluster()

    _validate_completed_without_timeout(system_controller_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_restore_playbook_timeout_fails_restore(request: FixtureRequest):
    """Restore hits its playbook timeout and leaves the subcloud in restore-failed.

    The restore runs without reinstalling the subcloud so the playbook starts quickly.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Create a central backup to restore from and unmanage the subcloud
        - Lower playbook_timeout and restart dcmanager-manager
        - Start recording the playbook process tree and snapshot the system controller

    Test Steps:
        1. Trigger a restore without reinstall and without waiting for it
        2. Wait for the deploy status to become restore-failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout and restart dcmanager-manager
        - Restore the subcloud from its central backup with a reinstall, then manage it
        - Delete the central backup created by the test
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    backup_keywords = DcManagerSubcloudBackupKeywords(system_controller_ssh)
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)
    subcloud_manager_keywords = DcManagerSubcloudManagerKeywords(system_controller_ssh)

    release = _get_subcloud_software_version(system_controller_ssh, subcloud_name)

    def recover_subcloud() -> None:
        """Reinstall the subcloud from its central backup, manage it again and delete the backup."""
        get_logger().log_teardown_step(f"Restore {subcloud_name} from its central backup with a reinstall")
        backup_keywords.restore_central_backup(subcloud_name, "N")
        get_logger().log_teardown_step(f"Manage {subcloud_name}")
        subcloud_manager_keywords.get_dcmanager_subcloud_manage(subcloud_name, timeout=MANAGE_TIMEOUT)
        get_logger().log_teardown_step(f"Delete the central backup of {subcloud_name}")
        backup_keywords.delete_central_backup(subcloud_name, release)

    request.addfinalizer(recover_subcloud)

    get_logger().log_setup_step(f"Create the central backup of {subcloud_name} to restore from")
    backup_keywords.create_central_backup(subcloud_name)
    get_logger().log_setup_step(f"Unmanage {subcloud_name}, which a restore requires")
    subcloud_manager_keywords.get_dcmanager_subcloud_unmanage(subcloud_name, UNMANAGE_TIMEOUT)

    _induce_playbook_timeout(request, system_controller_ssh, RESTORE_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, system_controller_ssh, RESTORE_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(system_controller_ssh).capture_baseline(subcloud_name)
    expected_playbook_timeout = _get_restore_playbook_timeout(RESTORE_INDUCED_TIMEOUT)

    get_logger().log_test_case_step(f"Trigger a restore of {subcloud_name} that exceeds its timeout")
    # --release is only accepted together with --with-install or --factory.
    backup_keywords.restore_subcloud_backup(_get_subcloud_password(subcloud_name), system_controller_ssh, subcloud=subcloud_name, with_install=False, wait=False)

    get_logger().log_test_case_step("Wait for the deploy status to become restore-failed")
    DcManagerSubcloudShowKeywords(system_controller_ssh).wait_for_state(subcloud_name, "deploy_status", DcManagerSubcloudListDeployEnum.RESTORE_FAILED.value, timeout=expected_playbook_timeout + RESTORE_FAILURE_MARGIN, check_interval=RESTORE_FAILURE_POLLING)

    _validate_timeout_handled(system_controller_ssh, baseline, subcloud_name, RESTORE_STAGE, expected_playbook_timeout, record_file)


# --- Rehome ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
@mark.lab_has_secondary_system_controller
def test_rehome_playbook_completes_within_timeout(request: FixtureRequest):
    """Rehome completes under the normal playbook timeout.

    Preconditions:
        - An online simplex subcloud running N release
        - A secondary system controller

    Setup:
        - Select the subcloud and its destination system controller
        - Snapshot the destination system controller

    Test Steps:
        1. Rehome the subcloud to the destination system controller and wait for it to complete
        2. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - Rehome the subcloud back to the origin system controller
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    origin_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    destination_ssh = _get_destination_system_controller_ssh(origin_ssh)
    deployment_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
    bootstrap_values = deployment_assets.get_bootstrap_file()
    install_values = deployment_assets.get_install_file()

    def rehome_back_to_origin() -> None:
        """Rehome the subcloud back to the origin, or recover it there if the rehome did not complete."""
        rehomed = _is_subcloud_in_list(destination_ssh, subcloud_name) and DcManagerSubcloudListKeywords(destination_ssh).get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status() == DcManagerSubcloudListDeployEnum.COMPLETE.value
        if rehomed:
            get_logger().log_teardown_step(f"Rehome {subcloud_name} back to the origin system controller")
            perform_rehome_operation(destination_ssh, origin_ssh, subcloud_name, bootstrap_values, install_values)
        else:
            get_logger().log_teardown_step(f"Hand {subcloud_name} back to the origin system controller")
            _recover_after_failed_rehome(origin_ssh, destination_ssh, subcloud_name)

    request.addfinalizer(rehome_back_to_origin)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(destination_ssh)
    expected_playbook_timeout = timeout_keywords.get_effective_playbook_timeout()
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Rehome {subcloud_name} to the destination system controller")
    perform_rehome_operation(origin_ssh, destination_ssh, subcloud_name, bootstrap_values, install_values)

    _validate_completed_without_timeout(destination_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
@mark.lab_has_secondary_system_controller
def test_rehome_playbook_timeout_fails_rehome(request: FixtureRequest):
    """Rehome hits the playbook timeout of the destination system controller and fails cleanly.

    Preconditions:
        - An online simplex subcloud running N release
        - A secondary system controller

    Setup:
        - Select the subcloud and its destination system controller
        - Synchronize the deployment assets and unmanage the subcloud on the origin
        - Lower playbook_timeout on the destination and restart its dcmanager-manager
        - Start recording the playbook process tree and snapshot the destination

    Test Steps:
        1. Trigger the rehome on the destination system controller
        2. Wait for the deploy status to become rehome-failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout on the destination and restart its dcmanager-manager
        - If the subcloud is online again on the origin, delete the failed record from the
          destination and manage the subcloud on the origin; otherwise fail and report the
          state left on both system controllers
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    origin_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    destination_ssh = _get_destination_system_controller_ssh(origin_ssh)
    deployment_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
    bootstrap_values = deployment_assets.get_bootstrap_file()
    install_values = deployment_assets.get_install_file()
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)

    def recover_subcloud() -> None:
        """Hand the subcloud back to the origin system controller, if the failed rehome allows it."""
        get_logger().log_teardown_step(f"Hand {subcloud_name} back to the origin system controller")
        _recover_after_failed_rehome(origin_ssh, destination_ssh, subcloud_name)

    request.addfinalizer(recover_subcloud)

    get_logger().log_setup_step("Synchronize the deployment assets between the system controllers")
    verify_software_release(destination_ssh)
    sync_deployment_assets_between_system_controllers(origin_ssh, destination_ssh, subcloud_name, bootstrap_values, install_values)
    if _get_management_status(origin_ssh, subcloud_name) == "managed":
        get_logger().log_setup_step(f"Unmanage {subcloud_name} on the origin system controller")
        DcManagerSubcloudManagerKeywords(origin_ssh).get_dcmanager_subcloud_unmanage(subcloud_name, UNMANAGE_TIMEOUT)

    _induce_playbook_timeout(request, destination_ssh, REHOME_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, destination_ssh, REHOME_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(destination_ssh).capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Trigger the rehome of {subcloud_name} that exceeds playbook_timeout")
    DcManagerSubcloudAddKeywords(destination_ssh).dcmanager_subcloud_add_migrate(subcloud_name, bootstrap_values=bootstrap_values, install_values=install_values)

    get_logger().log_test_case_step("Wait for the deploy status to become rehome-failed")
    DcManagerSubcloudListKeywords(destination_ssh).validate_subcloud_status(subcloud_name, status=DcManagerSubcloudListDeployEnum.REHOME_FAILED.value)

    _validate_timeout_handled(destination_ssh, baseline, subcloud_name, REHOME_STAGE, REHOME_INDUCED_TIMEOUT, record_file)


# --- Enroll ---


@mark.p2
@mark.lab_has_subcloud
def test_enroll_playbook_completes_within_timeout(request: FixtureRequest):
    """Enroll completes under the normal playbook timeout.

    Preconditions:
        - The first subcloud of the lab config is factory-installed and not yet enrolled

    Setup:
        - Verify the factory install completed
        - Snapshot the system controller

    Test Steps:
        1. Enroll the subcloud and wait for the deploy status to become complete
        2. Wait for the subcloud to be online
        3. Manage the subcloud
        4. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - None
    """
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    subcloud_name = lab_config.get_subcloud_names()[0]
    deployment_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    expected_playbook_timeout = timeout_keywords.get_effective_playbook_timeout()

    get_logger().log_setup_step(f"Verify the factory install of {subcloud_name} completed")
    validate_factory_install_complete(subcloud_name)
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Enroll {subcloud_name}")
    DcManagerSubcloudAddKeywords(system_controller_ssh).dcmanager_subcloud_add_enroll(subcloud_name, deployment_assets.get_bootstrap_file(), deployment_assets.get_install_file(), deployment_assets.get_deployment_config_file())
    DcManagerSubcloudListKeywords(system_controller_ssh).validate_subcloud_status(subcloud_name, status=DcManagerSubcloudListDeployEnum.COMPLETE.value)

    get_logger().log_test_case_step(f"Wait for {subcloud_name} to be online")
    _wait_for_subcloud_online(system_controller_ssh, subcloud_name)

    get_logger().log_test_case_step(f"Manage {subcloud_name}")
    DcManagerSubcloudManagerKeywords(system_controller_ssh).get_dcmanager_subcloud_manage(subcloud_name, timeout=MANAGE_TIMEOUT)

    _validate_completed_without_timeout(system_controller_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
def test_enroll_playbook_timeout_fails_enroll(request: FixtureRequest):
    """Enroll hits the playbook timeout and leaves the subcloud in enroll-failed.

    Preconditions:
        - The first subcloud of the lab config is factory-installed and not yet enrolled

    Setup:
        - Verify the factory install completed
        - Lower playbook_timeout and restart dcmanager-manager
        - Start recording the playbook process tree and snapshot the system controller

    Test Steps:
        1. Trigger the enroll
        2. Wait for the deploy status to become enroll-failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout and restart dcmanager-manager
        - Delete the failed subcloud and enroll it again with the normal timeout, then manage it
    """
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    subcloud_name = lab_config.get_subcloud_names()[0]
    deployment_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
    bootstrap_values = deployment_assets.get_bootstrap_file()
    install_values = deployment_assets.get_install_file()
    deployment_config_file = deployment_assets.get_deployment_config_file()
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)

    def recover_subcloud() -> None:
        """Delete the failed subcloud and enroll it again with the normal timeout."""
        get_logger().log_teardown_step(f"Delete the failed {subcloud_name} and enroll it again")
        if DcManagerSubcloudListKeywords(system_controller_ssh).get_dcmanager_subcloud_list().is_subcloud_in_output(subcloud_name):
            DcManagerSubcloudDeleteKeywords(system_controller_ssh).dcmanager_subcloud_delete(subcloud_name)
        DcManagerSubcloudAddKeywords(system_controller_ssh).dcmanager_subcloud_add_enroll(subcloud_name, bootstrap_values, install_values, deployment_config_file)
        DcManagerSubcloudListKeywords(system_controller_ssh).validate_subcloud_status(subcloud_name, status=DcManagerSubcloudListDeployEnum.COMPLETE.value)
        _wait_for_subcloud_online(system_controller_ssh, subcloud_name)
        DcManagerSubcloudManagerKeywords(system_controller_ssh).get_dcmanager_subcloud_manage(subcloud_name, timeout=MANAGE_TIMEOUT)

    request.addfinalizer(recover_subcloud)

    get_logger().log_setup_step(f"Verify the factory install of {subcloud_name} completed")
    validate_factory_install_complete(subcloud_name)

    _induce_playbook_timeout(request, system_controller_ssh, ENROLL_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, system_controller_ssh, ENROLL_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(system_controller_ssh).capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Trigger the enroll of {subcloud_name} that exceeds playbook_timeout")
    DcManagerSubcloudAddKeywords(system_controller_ssh).dcmanager_subcloud_add_enroll(subcloud_name, bootstrap_values, install_values, deployment_config_file)

    get_logger().log_test_case_step("Wait for the deploy status to become enroll-failed")
    DcManagerSubcloudListKeywords(system_controller_ssh).validate_subcloud_status(subcloud_name, status=DcManagerSubcloudListDeployEnum.ENROLL_FAILED.value)

    _validate_timeout_handled(system_controller_ssh, baseline, subcloud_name, ENROLL_STAGE, ENROLL_INDUCED_TIMEOUT, record_file)


# --- Prestage ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_prestage_playbook_completes_within_timeout(request: FixtureRequest):
    """Prestage completes under the normal playbook timeout.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud and snapshot the system controller

    Test Steps:
        1. Prestage the subcloud for install and wait for it to complete
        2. Validate the prestage status is complete
        3. Validate the playbook started with the normal timeout, no error is reported and dcmanager-manager is healthy

    Teardown:
        - Delete the prestaged data and clear the prestage status
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    release = str(CloudPlatformVersionManagerClass().get_sw_version())
    prestage_keywords = DcmanagerSubcloudPrestage(system_controller_ssh)
    timeout_keywords = DcManagerPlaybookTimeoutKeywords(system_controller_ssh)
    expected_playbook_timeout = timeout_keywords.get_effective_playbook_timeout()
    baseline = timeout_keywords.capture_baseline(subcloud_name)

    def clear_prestage() -> None:
        """Delete the prestaged data and clear the prestage status."""
        get_logger().log_teardown_step(f"Delete the prestaged data of {subcloud_name}")
        prestage_keywords.clear_prestaged_install_data(subcloud_name, release)

    request.addfinalizer(clear_prestage)

    get_logger().log_test_case_step(f"Prestage {subcloud_name} for install")
    prestage_succeeded = prestage_keywords.dcmanager_subcloud_prestage(subcloud_name, _get_subcloud_password(subcloud_name), release=release, for_install=True)
    validate_equals(prestage_succeeded, True, f"Prestage of {subcloud_name} succeeded")

    get_logger().log_test_case_step("Validate the prestage status is complete")
    prestage_status = DcManagerSubcloudShowKeywords(system_controller_ssh).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_prestage_status()
    validate_equals(prestage_status, "complete", f"Prestage status of {subcloud_name} is complete")

    _validate_completed_without_timeout(system_controller_ssh, baseline, subcloud_name, expected_playbook_timeout)


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_prestage_playbook_timeout_fails_prestage(request: FixtureRequest):
    """Prestage hits the playbook timeout and leaves the prestage status failed.

    Preconditions:
        - An online simplex subcloud running N release

    Setup:
        - Select the subcloud
        - Lower playbook_timeout and restart dcmanager-manager
        - Start recording the playbook process tree and snapshot the system controller

    Test Steps:
        1. Trigger a prestage for install without waiting for completion
        2. Wait for the prestage status to become failed
        3. Validate the playbook was killed, the timeout is listed in the subcloud errors and dcmanager-manager is healthy

    Teardown:
        - Restore playbook_timeout and restart dcmanager-manager
        - Delete the partially prestaged data and clear the failed prestage status
    """
    get_logger().log_setup_step("Select an online simplex subcloud running N release")
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(availability=DcManagerSubcloudListAvailabilityEnum.ONLINE, load="N", lab_type=LabTypeEnum.SIMPLEX)
    subcloud_name = result.get_name()
    release = str(CloudPlatformVersionManagerClass().get_sw_version())
    subcloud_password = _get_subcloud_password(subcloud_name)
    prestage_keywords = DcmanagerSubcloudPrestage(system_controller_ssh)
    record_file = RECORD_FILE_TEMPLATE.format(subcloud_name=subcloud_name)

    def clear_prestage() -> None:
        """Delete what the interrupted prestage left behind and clear its failed status."""
        get_logger().log_teardown_step(f"Delete the partially prestaged data of {subcloud_name}")
        prestage_keywords.clear_prestaged_install_data(subcloud_name, release)

    request.addfinalizer(clear_prestage)
    _induce_playbook_timeout(request, system_controller_ssh, PRESTAGE_INDUCED_TIMEOUT)
    _start_playbook_recorder(request, system_controller_ssh, PRESTAGE_PLAYBOOK, record_file)
    baseline = DcManagerPlaybookTimeoutKeywords(system_controller_ssh).capture_baseline(subcloud_name)

    get_logger().log_test_case_step(f"Trigger a prestage of {subcloud_name} that exceeds playbook_timeout")
    prestage_keywords.dcmanager_subcloud_prestage(subcloud_name, subcloud_password, release=release, for_install=True, wait_completion=False)

    get_logger().log_test_case_step("Wait for the prestage status to become failed")
    prestage_keywords.wait_for_prestage(subcloud=subcloud_name, expected_end_state="failed", check_interval=PRESTAGE_FAILURE_POLLING, timeout=PRESTAGE_FAILURE_TIMEOUT)

    _validate_timeout_handled(system_controller_ssh, baseline, subcloud_name, PRESTAGE_STAGE, PRESTAGE_INDUCED_TIMEOUT, record_file)
