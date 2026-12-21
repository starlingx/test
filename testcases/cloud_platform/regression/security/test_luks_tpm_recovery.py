"""Tests for the LUKS passphrase in TPM: command line leaks, backup, foreign NV index, owner-auth faults and upgrade.

The tests of owner-auth faults and of the foreign NV index change the TPM or the owner auth file and
reboot the host. Run them only on a sacrificial host. The upgrade tests need a host that was upgraded
and not yet committed. Texts and triggers marked "confirm with dev" are guesses, adjust them on the first run.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than, validate_greater_than_or_equal, validate_not_equals
from keywords.cloud_platform.security.luks_tpm.luks_tpm_recovery_keywords import LuksTpmRecoveryKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords


def _get_active_host_name(active_ssh: SSHConnection) -> str:
    """Get the name of the active controller.

    Args:
        active_ssh (SSHConnection): SSH connection to the active controller.

    Returns:
        str: Host name of the active controller.
    """
    return SystemHostListKeywords(active_ssh).get_active_controller().get_host_name()


@mark.p0
def test_luks_tpm_cryptsetup_passphrase_via_stdin(request: FixtureRequest):
    """cryptsetup gets the passphrase on stdin and the passphrase is in no trace or command line.

    Test Steps:
        - Trace luks-fs-mgr while it runs cryptsetup and verify every call uses --key-file=-
        - Verify the passphrase is in neither the trace nor the kernel command line
    """
    luks_tpm = LuksTpmRecoveryKeywords(LabConnectionKeywords().get_active_controller_ssh())
    request.addfinalizer(luks_tpm.remove_trace_file)

    get_logger().log_test_case_step("Tracing the cryptsetup calls of luks-fs-mgr")
    calls, calls_with_stdin = luks_tpm.trace_cryptsetup_calls()
    validate_greater_than(calls, 0, "luks-fs-mgr should run cryptsetup during the trace (trigger: confirm with dev)")
    validate_equals(calls_with_stdin, calls, "every cryptsetup call should use --key-file=-")

    get_logger().log_test_case_step("Checking the passphrase is not in the trace or the command line")
    validate_equals(luks_tpm.count_passphrase_leaks(), 0, "the passphrase should not appear in the trace or in /proc/cmdline")


@mark.p1
def test_luks_tpm_owner_auth_file_not_in_backup():
    """The owner auth file is not in the backup archive and is still on the host with the right mode.

    Test Steps:
        - Verify the newest backup archive holds no owner auth file (archive path: confirm with dev)
        - Verify the owner auth file is present with mode 400 and the volume is active
    """
    luks_tpm = LuksTpmRecoveryKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the backup archive")
    validate_equals(luks_tpm.count_owner_auth_in_newest_backup(), 0, "the backup should not hold the owner auth file")

    get_logger().log_test_case_step("Checking the owner auth file and the volume")
    validate_equals(luks_tpm.get_owner_auth_file_info().get_permissions(), "400", "the owner auth file should be mode 400")
    validate_equals(luks_tpm.is_luks_volume_active(), True, "the LUKS volume should be active")


@mark.p1
def test_luks_tpm_foreign_nv_index_not_overwritten(request: FixtureRequest):
    """A foreign NV index at the passphrase handle is kept, the host falls back to HWID and the volume stays active.

    Run on a host still on HWID with the owner auth file present, on a sacrificial TPM or VM.

    Setup:
        - Validate the destructive-test preconditions

    Test Steps:
        - Create a foreign NV index at the passphrase handle and record its hash
        - Reboot the host to trigger adoption (trigger: confirm with dev)
        - Verify the host is on HWID, the index content and size are unchanged and the volume is active
    """
    lab_connect = LabConnectionKeywords()
    active_ssh = lab_connect.get_active_controller_ssh()
    luks_tpm = LuksTpmRecoveryKeywords(active_ssh)
    host_name = _get_active_host_name(active_ssh)
    luks_tpm.validate_destructive_preconditions("HWID")
    request.addfinalizer(lambda: LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh()).undefine_nv_index())

    get_logger().log_test_case_step("Creating a foreign NV index at the passphrase handle")
    validate_equals(luks_tpm.define_foreign_nv_index().get_return_code(), 0, "the foreign NV index should be created")
    hash_before = luks_tpm.get_foreign_nv_hash()
    validate_not_equals(hash_before, "", "the foreign NV index should be readable")

    get_logger().log_test_case_step("Rebooting to trigger adoption")
    validate_equals(luks_tpm.reboot_host_and_wait(active_ssh, host_name), True, f"{host_name} should reboot and become available")

    get_logger().log_test_case_step("Checking the fallback to HWID and the foreign index")
    luks_tpm = LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh())
    validate_equals(luks_tpm.is_hwid_passphrase_type(), True, "the host should stay on the HWID passphrase")
    validate_equals(luks_tpm.get_foreign_nv_hash(), hash_before, "the foreign NV index content should not change")
    validate_equals(luks_tpm.get_nv_index_info().get_size(), luks_tpm.FOREIGN_SIZE, "the foreign NV index should keep its size")
    validate_equals(luks_tpm.is_luks_volume_active(), True, "the LUKS volume should be active")


@mark.p1
def test_luks_tpm_owner_auth_rotation_without_file_raises_fault(request: FixtureRequest):
    """A TPM owner auth changed without the file raises an owner auth fault and leaves the vault intact.

    Run on a committed TPM host that is a sacrificial one. On a simplex host the volume stays down until the cleanup.

    Setup:
        - Validate the destructive-test preconditions

    Test Steps:
        - Change the TPM owner auth and keep the owner auth file stale, then reboot
        - Verify the journal names the owner auth fault, recoverVault is not called and an alarm is raised
        - Verify the passphrase type is still TPM and the LUKS header holds one keyslot
        - The cleanup restores the owner auth and reboots
    """
    lab_connect = LabConnectionKeywords()
    active_ssh = lab_connect.get_active_controller_ssh()
    luks_tpm = LuksTpmRecoveryKeywords(active_ssh)
    host_name = _get_active_host_name(active_ssh)
    luks_tpm.validate_destructive_preconditions("TPM")

    def cleanup() -> None:
        recovery = LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh())
        recovery.restore_rotated_owner_auth()
        recovery.reboot_host_and_wait(lab_connect.get_active_controller_ssh(), host_name)

    request.addfinalizer(cleanup)

    get_logger().log_test_case_step("Changing the owner auth without the file and rebooting")
    validate_equals(luks_tpm.rotate_owner_auth_without_file().get_return_code(), 0, "the owner auth change should succeed")
    validate_equals(luks_tpm.reboot_host_and_wait(active_ssh, host_name, available=False), True, f"{host_name} should reboot")

    get_logger().log_test_case_step("Checking the fault, the alarm and the vault")
    luks_tpm = LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh())
    validate_greater_than(luks_tpm.count_journal_lines(luks_tpm.OWNER_AUTH_FAULT_PATTERN), 0, "the journal should name the owner auth fault (wording: confirm with dev)")
    validate_equals(luks_tpm.count_journal_lines("recoverVault"), 0, "recoverVault should not be called")
    validate_equals(luks_tpm.has_owner_auth_alarm(lab_connect.get_active_controller_ssh()), True, "an owner auth alarm should be raised (alarm ID: confirm with dev)")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the passphrase type should stay TPM")
    validate_equals(luks_tpm.count_keyslots_on_device(), 1, "the LUKS header should hold one keyslot")


@mark.p1
def test_luks_tpm_owner_auth_file_lost_raises_fault(request: FixtureRequest):
    """An emptied owner auth file raises an owner auth fault, with no HWID fallback and no recoverVault.

    Run on a committed TPM host that is a sacrificial one. The cleanup restores the file and reboots.
    The recovery by tpm2_clear is destructive and is not run here (steps: confirm with dev).

    Setup:
        - Validate the destructive-test preconditions

    Test Steps:
        - Empty the owner auth file and reboot
        - Verify the journal names the owner auth fault and an alarm is raised
        - Verify the passphrase type is still TPM, one keyslot remains and recoverVault is not called
    """
    lab_connect = LabConnectionKeywords()
    active_ssh = lab_connect.get_active_controller_ssh()
    luks_tpm = LuksTpmRecoveryKeywords(active_ssh)
    host_name = _get_active_host_name(active_ssh)
    luks_tpm.validate_destructive_preconditions("TPM")

    def cleanup() -> None:
        recovery = LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh())
        recovery.restore_owner_auth_file()
        recovery.reboot_host_and_wait(lab_connect.get_active_controller_ssh(), host_name)

    request.addfinalizer(cleanup)

    get_logger().log_test_case_step("Emptying the owner auth file and rebooting")
    luks_tpm.save_and_truncate_owner_auth_file()
    validate_equals(luks_tpm.reboot_host_and_wait(active_ssh, host_name, available=False), True, f"{host_name} should reboot")

    get_logger().log_test_case_step("Checking the fault, the alarm and the vault")
    luks_tpm = LuksTpmRecoveryKeywords(lab_connect.get_active_controller_ssh())
    validate_greater_than(luks_tpm.count_journal_lines(luks_tpm.OWNER_AUTH_FAULT_PATTERN + "|integrity"), 0, "the journal should name the owner auth fault (wording: confirm with dev)")
    validate_equals(luks_tpm.has_owner_auth_alarm(lab_connect.get_active_controller_ssh()), True, "an owner auth alarm should be raised (alarm ID: confirm with dev)")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the passphrase type should stay TPM, with no HWID fallback")
    validate_equals(luks_tpm.count_keyslots_on_device(), 1, "the LUKS header should hold one keyslot")
    validate_equals(luks_tpm.count_journal_lines("recoverVault"), 0, "recoverVault should not be called")


@mark.p0
def test_luks_tpm_upgrade_keeps_two_keyslots_until_commit():
    """After an upgrade that is not committed the host is on TPM with two keyslots, and the removal does not run.

    Run on a host that was upgraded from a release on HWID and not yet committed.

    Test Steps:
        - Verify the passphrase type is TPM, the upgrade flag exists and there are two keyslots
        - Verify the journal shows the key was added and not removed
        - Send the removal signal and verify there are still two keyslots
    """
    luks_tpm = LuksTpmRecoveryKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the state before the commit")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the host should be on the TPM passphrase")
    validate_equals(luks_tpm.is_upgrade_flag_present(), True, "the upgrade flag should exist before the commit")
    validate_equals(luks_tpm.count_keyslots_on_device(), 2, "the host should hold the TPM and the HWID keyslot")
    validate_greater_than_or_equal(luks_tpm.count_journal_lines("luksAddKey", current_boot_only=False), 1, "the journal should show the TPM key was added")
    validate_equals(luks_tpm.count_journal_lines("luksRemoveKey", current_boot_only=False), 0, "no key should be removed before the commit")

    get_logger().log_test_case_step("Sending the removal signal before the commit")
    luks_tpm.send_removal_signal()
    validate_equals(luks_tpm.count_keyslots_on_device(), 2, "the HWID keyslot should stay while the upgrade is not committed")


@mark.p0
def test_luks_tpm_upgrade_commit_removes_hwid_keyslot():
    """After the deploy commit the HWID keyslot is removed on the removal signal and one TPM keyslot remains.

    Run on the host of the previous test, after the deploy commit.

    Test Steps:
        - Verify the upgrade flag is gone
        - Send the removal signal and verify the keyslot count reaches one
        - Verify the journal shows luksRemoveKey, the type is TPM and the volume is active
    """
    luks_tpm = LuksTpmRecoveryKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the upgrade is committed")
    validate_equals(luks_tpm.is_upgrade_flag_present(), False, "the upgrade flag should be gone after the commit")

    get_logger().log_test_case_step("Sending the removal signal")
    luks_tpm.send_removal_signal()
    validate_equals(luks_tpm.count_keyslots_on_device(), 1, "only the TPM keyslot should remain (wait and wording: confirm with dev)")
    validate_greater_than_or_equal(luks_tpm.count_journal_lines("luksRemoveKey", current_boot_only=False), 1, "the journal should show the HWID key was removed")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the passphrase type should be TPM")
    validate_equals(luks_tpm.is_luks_volume_active(), True, "the LUKS volume should be active")


@mark.p1
def test_luks_tpm_skip_release_upgrade_ends_on_tpm():
    """After a skip-release upgrade the host tried the HWID variants, opened the volume and ended on one TPM keyslot.

    Run on a host upgraded from a release before the TPM one, after the deploy commit.

    Test Steps:
        - Verify the journal shows the HWID variants were tried (wording: confirm with dev)
        - Verify the type is TPM, there is one keyslot and the volume is active
    """
    luks_tpm = LuksTpmRecoveryKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the variant trial and the end state")
    validate_greater_than_or_equal(luks_tpm.count_journal_lines("variant|legacy", current_boot_only=False), 1, "the journal should show the HWID variants were tried")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the passphrase type should be TPM")
    validate_equals(luks_tpm.count_keyslots_on_device(), 1, "the LUKS header should hold one keyslot")
    validate_equals(luks_tpm.is_luks_volume_active(), True, "the LUKS volume should be active")
