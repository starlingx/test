"""Tests for the LUKS passphrase stored in a TPM device (TCPG-1619).

These tests read the state of a host that already adopted the TPM passphrase. They change nothing,
except the TPM lockout counter, which is restored if a test raises it.
The case IDs (1619-TSn) are the ones of the TCPG-1619 test plan.
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_not_equals, validate_not_none
from keywords.cloud_platform.security.luks_tpm.luks_tpm_keywords import LuksTpmKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p0
def test_luks_tpm_single_keyslot():
    """The LUKS volume holds exactly one keyslot once the TPM passphrase is adopted (1619-TS2).

    Test Steps:
        - Check the tpm2 tools are installed and the host records the TPM passphrase type
        - Count the keyslots in the LUKS header
        - Verify there is exactly one
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the host has adopted the TPM passphrase")
    validate_equals(luks_tpm.are_tpm_tools_installed(), True, "the tpm2 tools should be installed")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the host should record the TPM passphrase type")

    get_logger().log_test_case_step("Counting the keyslots of the LUKS header")
    validate_equals(luks_tpm.get_keyslot_count(), 1, "the LUKS volume should have exactly one keyslot")


@mark.p0
def test_luks_tpm_nv_index_holds_passphrase():
    """The passphrase NV index exists under the owner hierarchy and holds 32 bytes (1619-TS3).

    Test Steps:
        - Check the tpm2 tools are installed and the host records the TPM passphrase type
        - Read the public part of the NV index and verify its attributes and size
        - Read the passphrase with the platform owner auth and verify its length
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the host has adopted the TPM passphrase")
    validate_equals(luks_tpm.are_tpm_tools_installed(), True, "the tpm2 tools should be installed")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the host should record the TPM passphrase type")

    get_logger().log_test_case_step("Reading the public part of the NV index")
    nv_index = luks_tpm.get_nv_index_info()
    validate_not_none(nv_index, f"the NV index {luks_tpm.get_nv_handle()} should be defined")
    validate_equals(nv_index.has_attribute("ownerread"), True, "the NV index should be readable by the owner")
    validate_equals(nv_index.has_attribute("ownerwrite"), True, "the NV index should be writable by the owner")
    validate_equals(nv_index.has_attribute("written"), True, "the NV index should have been written")
    validate_equals(nv_index.get_size(), luks_tpm.PASSPHRASE_SIZE, "the NV index should be 32 bytes")

    get_logger().log_test_case_step("Reading the passphrase with the owner auth")
    validate_equals(luks_tpm.get_passphrase_length(), luks_tpm.PASSPHRASE_SIZE, "the passphrase read should be 32 bytes")


@mark.p1
def test_luks_tpm_access_via_resource_manager():
    """The TPM is reached through the tpm2-abrmd resource manager, which the daemon does not wait for (1619-TS4).

    Test Steps:
        - Check the tpm2 tools are installed and the host records the TPM passphrase type
        - Check the tpm2-abrmd service is active
        - Read the passphrase through the resource manager and verify its length
        - Verify the luks-fs-mgr unit has no After, Wants or Requires on tpm2-abrmd
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the host has adopted the TPM passphrase")
    validate_equals(luks_tpm.are_tpm_tools_installed(), True, "the tpm2 tools should be installed")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the host should record the TPM passphrase type")

    get_logger().log_test_case_step("Checking the resource manager is active and serves a read")
    validate_equals(luks_tpm.is_resource_manager_active(), True, "tpm2-abrmd should be active")
    validate_equals(luks_tpm.get_passphrase_length(), luks_tpm.PASSPHRASE_SIZE, "the read through tabrmd should return 32 bytes")

    get_logger().log_test_case_step("Checking luks-fs-mgr does not depend on the resource manager")
    validate_equals(luks_tpm.count_resource_manager_dependencies(), 0, "luks-fs-mgr should not be ordered after, want or require tpm2-abrmd")


@mark.p0
def test_luks_tpm_owner_auth_file_permissions():
    """The platform owner auth file has the right permissions, owner and size (1619-TS13).

    Test Steps:
        - Read the permissions, owner, group and size of the owner auth file
        - Verify mode 400, owner root, group root and 32 bytes
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Reading the owner auth file metadata")
    file_info = luks_tpm.get_owner_auth_file_info()

    get_logger().log_test_case_step("Verifying the owner auth file metadata")
    validate_equals(file_info.get_permissions(), "400", "the owner auth file should be readable by its owner only")
    validate_equals(file_info.get_owner(), "root", "the owner auth file should belong to root")
    validate_equals(file_info.get_group(), "root", "the owner auth file should belong to group root")
    validate_equals(file_info.get_size(), luks_tpm.PASSPHRASE_SIZE, "the owner auth file should hold 32 bytes")


@mark.p0
def test_luks_tpm_wrong_owner_auth_rejected(request: FixtureRequest):
    """The TPM rejects a read of the passphrase with a wrong owner auth (1619-TS19).

    The plan leaves one point open: whether the TPM answers 0x98e or 0x9a2, and whether the lockout
    counter moves. This test accepts either answer and logs what it saw. The counter is cleared at the
    end if the read raised it.

    Test Steps:
        - Check the tpm2 tools are installed and the host records the TPM passphrase type
        - Record the lockout counter
        - Read the NV index with a wrong owner auth and verify an authorization error
        - Record the lockout counter again
        - Verify the read with the correct owner auth still works
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the host has adopted the TPM passphrase")
    validate_equals(luks_tpm.are_tpm_tools_installed(), True, "the tpm2 tools should be installed")
    validate_equals(luks_tpm.get_passphrase_type(), "TPM", "the host should record the TPM passphrase type")

    get_logger().log_test_case_step("Recording the lockout counter")
    baseline_counter = luks_tpm.get_lockout_counter()
    request.addfinalizer(lambda: luks_tpm.clear_lockout_if_raised(baseline_counter))

    get_logger().log_test_case_step("Reading the NV index with a wrong owner auth")
    result = luks_tpm.try_read_passphrase_with_wrong_auth()
    get_logger().log_info(f"Wrong owner auth read: exit code {result.get_return_code()}, output: {result.get_output()}")
    validate_not_equals(result.get_return_code(), 0, "the read with a wrong owner auth should fail")
    validate_equals(luks_tpm.is_authorization_error(result), True, "the failure should be an authorization error")

    get_logger().log_test_case_step("Recording the lockout counter after the rejected read")
    get_logger().log_info(f"Lockout counter: {baseline_counter} before, {luks_tpm.get_lockout_counter()} after")

    get_logger().log_test_case_step("Verifying the correct owner auth still works")
    validate_equals(luks_tpm.get_passphrase_length(), luks_tpm.PASSPHRASE_SIZE, "the read with the correct owner auth should return 32 bytes")


@mark.p0
def test_luks_tpm_non_root_access_denied():
    """A user outside root and the TPM group cannot reach the TPM device (1619-TS20).

    Test Steps:
        - Check the tpm2 tools are installed
        - Check the logged-in user is neither root nor in the TPM group
        - Try to read the NV index through the device node as that user
        - Verify the operating system refuses it with permission denied
    """
    luks_tpm = LuksTpmKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Checking the test user has no TPM privilege")
    validate_equals(luks_tpm.are_tpm_tools_installed(), True, "the tpm2 tools should be installed")
    validate_equals(luks_tpm.is_current_user_root_or_in_tpm_group(), False, "the test user should be neither root nor in the tss group")

    get_logger().log_test_case_step("Reading the NV index through the device node as a non-root user")
    result = luks_tpm.try_read_passphrase_as_current_user()
    get_logger().log_info(f"Non-root read: exit code {result.get_return_code()}, output: {result.get_output()}")
    validate_equals(luks_tpm.is_permission_denied(result), True, "the operating system should refuse access to the TPM device")
