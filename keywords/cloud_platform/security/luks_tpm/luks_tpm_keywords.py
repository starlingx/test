"""Keywords for LUKS passphrase in TPM device validation."""

import re
from typing import Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.security.luks_tpm.objects.tpm_command_result import TpmCommandResult
from keywords.cloud_platform.security.luks_tpm.objects.tpm_file_info import TpmFileInfo
from keywords.cloud_platform.security.luks_tpm.objects.tpm_nv_index_info import TpmNvIndexInfo
from keywords.cloud_platform.security.luks_tpm.objects.tpm_nv_public_output import TpmNvPublicOutput


class LuksTpmKeywords(BaseKeyword):
    """Keywords for the LUKS passphrase stored in a TPM NV index.

    luks-fs-mgr keeps the LUKS passphrase in a TPM NV index under the owner hierarchy. The owner
    auth is read from a root-only platform file. These keywords inspect that state and exercise
    the access restrictions. The owner auth is never put on a command line from the test side: it
    is read on the lab inside a quoted sh -c, so the automation log never shows it.
    """

    SERVICE_NAME = "luks-fs-mgr"
    RESOURCE_MANAGER_SERVICE = "tpm2-abrmd"
    TPM_DEVICE_NODE = "/dev/tpm0"
    TPM_RESOURCE_MANAGER_NODE = "/dev/tpmrm0"
    OWNER_AUTH_FILE = "/etc/platform/.tpm_owner_auth"
    CREATED_LUKS_FILE = "/etc/luks-fs-mgr.d/created_luks.json"
    LUKS_MAPPER_NAME = "luks_encrypted_vault"
    NV_INDEX = 0x01800001  # design handle of the passphrase index, confirm with dev
    PASSPHRASE_SIZE = 32
    TCTI = "tabrmd:"
    TPM_TOOLS = ("tpm2_nvread", "tpm2_nvreadpublic", "tpm2_getcap", "tpm2_dictionarylockout")
    NV_DESIGN_RANGE_START = 0x01800000  # LUKS passphrase NV handle range from the design, confirm with dev
    NV_DESIGN_RANGE_END = 0x018000FF
    WRONG_OWNER_AUTH = "00" * 32
    TPM_GROUP = "tss"

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the LUKS TPM keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the controller to act on.
        """
        self.ssh_connection = ssh_connection

    def get_nv_handle(self) -> str:
        """Get the passphrase NV index handle in the form the tpm2 tools take.

        Returns:
            str: Handle such as 0x01800001.
        """
        return f"0x{self.NV_INDEX:08x}"

    def _output_text(self, output: object) -> str:
        """Join the output of an SSH command into one text.

        Args:
            output (object): Output returned by the SSH connection, a string or a list of lines.

        Returns:
            str: The output as one text.
        """
        return "\n".join(output) if isinstance(output, list) else str(output)

    def _run_as_root(self, command: str) -> TpmCommandResult:
        """Run a command as root through sh -c and return its exit code and output.

        The command must not contain single quotes. Add 2>&1 inside the command to see its errors.

        Args:
            command (str): Command to run.

        Returns:
            TpmCommandResult: Exit code and output of the command.

        Raises:
            KeywordException: If the exit code is not available.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c '{command}'")
        return self._make_result(output)

    def _run_as_user(self, command: str) -> TpmCommandResult:
        """Run a command as the logged-in user and return its exit code and output.

        Args:
            command (str): Command to run.

        Returns:
            TpmCommandResult: Exit code and output of the command.

        Raises:
            KeywordException: If the exit code is not available.
        """
        output = self.ssh_connection.send(command)  # no validation needed: the caller reads the exit code from the result
        return self._make_result(output)

    def _make_result(self, output: object) -> TpmCommandResult:
        """Build a command result from the last SSH command.

        Args:
            output (object): Output returned by the SSH connection.

        Returns:
            TpmCommandResult: Exit code and output of the command.

        Raises:
            KeywordException: If the exit code is not available.
        """
        return_code = self.ssh_connection.get_return_code()
        if return_code is None:
            raise KeywordException("The exit code of the command is not available")
        return TpmCommandResult(return_code, self._output_text(output).strip())

    def are_tpm_device_nodes_present(self) -> bool:
        """Check whether the TPM device node and the resource manager device node exist.

        Returns:
            bool: True if both device nodes exist.
        """
        result = self._run_as_user(f"ls {self.TPM_DEVICE_NODE} {self.TPM_RESOURCE_MANAGER_NODE} 2>&1")
        return result.get_return_code() == 0

    def is_tpm_device_node_present(self) -> bool:
        """Check whether the TPM device node exists.

        Returns:
            bool: True if /dev/tpm0 exists.
        """
        result = self._run_as_user(f"ls {self.TPM_DEVICE_NODE} 2>&1")
        return result.get_return_code() == 0

    def are_tpm_tools_installed(self) -> bool:
        """Check whether the tpm2 command line tools used by the tests are installed.

        Returns:
            bool: True if every tool is found.
        """
        result = self._run_as_user(f"which {' '.join(self.TPM_TOOLS)} 2>&1")
        return result.get_return_code() == 0

    def get_passphrase_type(self) -> str:
        """Get the passphrase type luks-fs-mgr recorded for the LUKS volume.

        Returns:
            str: The recorded type, for example TPM or HWID_V2.

        Raises:
            KeywordException: If the file cannot be read or holds no passphrase type.
        """
        result = self._run_as_root(f"grep -i passphrase_type {self.CREATED_LUKS_FILE} 2>&1")
        match = re.search(r'"PASSPHRASE_TYPE"\s*:\s*"([^"]+)"', result.get_output(), re.IGNORECASE)
        if result.get_return_code() != 0 or not match:
            raise KeywordException(f"No PASSPHRASE_TYPE found in {self.CREATED_LUKS_FILE}: {result.get_output()}")
        return match.group(1)

    def get_backing_device(self) -> str:
        """Get the device that backs the open LUKS volume.

        Returns:
            str: Device path, for example /dev/loop0.

        Raises:
            KeywordException: If the volume is not open or no device is reported.
        """
        result = self._run_as_root(f"cryptsetup status {self.LUKS_MAPPER_NAME} 2>&1")
        match = re.search(r"^\s*device:\s*(\S+)\s*$", result.get_output(), re.MULTILINE)
        if result.get_return_code() != 0 or not match:
            raise KeywordException(f"Cannot find the device of {self.LUKS_MAPPER_NAME}: {result.get_output()}")
        return match.group(1)

    def get_keyslot_count(self) -> int:
        """Count the active keyslots of the LUKS volume.

        Returns:
            int: Number of keyslots in the Keyslots section of the LUKS2 header.

        Raises:
            KeywordException: If the header cannot be read or has no Keyslots section.
        """
        device = self.get_backing_device()
        result = self._run_as_root(f"cryptsetup luksDump {device} 2>&1")
        if result.get_return_code() != 0:
            raise KeywordException(f"cryptsetup luksDump {device} failed: {result.get_output()}")
        section = re.search(r"^Keyslots:\s*\n(.*?)(?=^\S)", result.get_output() + "\nEND", re.MULTILINE | re.DOTALL)
        if not section:
            raise KeywordException("No Keyslots section in the LUKS header")
        return len(re.findall(r"^ {2}\d+: luks2\s*$", section.group(1), re.MULTILINE))

    def get_nv_index_info(self) -> Optional[TpmNvIndexInfo]:
        """Read the public part of the passphrase NV index.

        Returns:
            Optional[TpmNvIndexInfo]: The NV index, or None if it is not defined or cannot be read.
        """
        result = self._run_as_root(f"tpm2_nvreadpublic -T {self.TCTI} {self.get_nv_handle()} 2>&1")
        if result.get_return_code() != 0:
            get_logger().log_info(f"tpm2_nvreadpublic failed: {result.get_output()}")
            return None
        return TpmNvPublicOutput(result.get_output()).get_index_info(self.NV_INDEX)

    def get_nv_indexes_in_design_range(self) -> list[TpmNvIndexInfo]:
        """List the NV indexes of the TPM whose handle is in the LUKS passphrase design range.

        Returns:
            list[TpmNvIndexInfo]: The NV indexes with a handle from 0x01800000 to 0x018000FF.

        Raises:
            KeywordException: If the NV indexes cannot be listed.
        """
        result = self._run_as_root(f"tpm2_nvreadpublic -T {self.TCTI} 2>&1")
        if result.get_return_code() != 0:
            raise KeywordException(f"Cannot list the NV indexes: {result.get_output()}")
        indexes = TpmNvPublicOutput(result.get_output()).get_indexes()
        return [index for index in indexes if self.NV_DESIGN_RANGE_START <= index.get_index() <= self.NV_DESIGN_RANGE_END]

    def is_luks_volume_active(self) -> bool:
        """Check whether the LUKS volume is open.

        Returns:
            bool: True if cryptsetup reports the volume as active.
        """
        result = self._run_as_root(f"cryptsetup status {self.LUKS_MAPPER_NAME} 2>&1")
        return result.get_return_code() == 0 and re.search(r"\bis active\b", result.get_output()) is not None

    def is_hwid_passphrase_type(self) -> bool:
        """Check whether the host records a hardware ID based passphrase type.

        Returns:
            bool: True if the recorded type is HWID or HWID_V2.
        """
        return self.get_passphrase_type().upper() in ("HWID", "HWID_V2")

    def count_tpm_commands_in_journal(self) -> int:
        """Count the lines of the luks-fs-mgr journal that show a tpm2 command being run.

        A host without a TPM must never run one. Lines that only say the TPM was skipped do not count.

        Returns:
            int: Number of journal lines that name a tpm2 tool.
        """
        result = self._run_as_root(f"journalctl -u {self.SERVICE_NAME} --no-pager 2>&1 | grep -ci tpm2_")
        digits = re.findall(r"^\s*(\d+)\s*$", result.get_output(), re.MULTILINE)
        if not digits:
            raise KeywordException(f"Cannot read the {self.SERVICE_NAME} journal: {result.get_output()}")
        return int(digits[-1])

    def get_passphrase_length(self) -> int:
        """Read the passphrase from the NV index with the platform owner auth and return its length.

        The passphrase is piped to wc and never returned. The owner auth is read on the lab, so it
        does not appear in the command that is logged.

        Returns:
            int: Number of bytes read, 0 if the read failed.
        """
        owner_auth = f'$(od -An -v -tx1 {self.OWNER_AUTH_FILE} | tr -d " \\n")'
        result = self._run_as_root(f"tpm2_nvread -T {self.TCTI} {self.get_nv_handle()} -C o -P hex:{owner_auth} -s {self.PASSPHRASE_SIZE} | wc -c")
        digits = re.findall(r"^\s*(\d+)\s*$", result.get_output(), re.MULTILINE)
        return int(digits[-1]) if digits else 0

    def is_resource_manager_active(self) -> bool:
        """Check whether the tpm2-abrmd resource manager service is active.

        Returns:
            bool: True if the service is active.
        """
        result = self._run_as_user(f"systemctl is-active {self.RESOURCE_MANAGER_SERVICE}")
        return result.get_output() == "active"

    def count_resource_manager_dependencies(self) -> int:
        """Count the places where the luks-fs-mgr unit depends on the resource manager.

        The unit must not be ordered after, want or require tpm2-abrmd, because that would delay
        boot by about 90 seconds on a host where the TPM device never appears.

        Returns:
            int: Number of After, Wants and Requires entries that name the resource manager.
        """
        result = self._run_as_user(f"systemctl show {self.SERVICE_NAME} -p After -p Wants -p Requires | grep -c {self.RESOURCE_MANAGER_SERVICE}")
        digits = re.findall(r"^\s*(\d+)\s*$", result.get_output(), re.MULTILINE)
        if not digits:
            raise KeywordException(f"Cannot read the dependencies of {self.SERVICE_NAME}: {result.get_output()}")
        return int(digits[-1])

    def get_owner_auth_file_info(self) -> TpmFileInfo:
        """Get the permissions, owner, group and size of the platform owner auth file.

        Returns:
            TpmFileInfo: The file metadata.

        Raises:
            KeywordException: If the file does not exist or stat output is not understood.
        """
        result = self._run_as_root(f'stat -c "%a %U %G %s" {self.OWNER_AUTH_FILE} 2>&1')
        match = re.search(r"^(\d+)\s+(\S+)\s+(\S+)\s+(\d+)\s*$", result.get_output(), re.MULTILINE)
        if result.get_return_code() != 0 or not match:
            raise KeywordException(f"Cannot stat {self.OWNER_AUTH_FILE}: {result.get_output()}")
        return TpmFileInfo(match.group(1), match.group(2), match.group(3), int(match.group(4)))

    def try_read_passphrase_with_wrong_auth(self) -> TpmCommandResult:
        """Try to read the passphrase NV index with an owner auth that is wrong.

        Returns:
            TpmCommandResult: Exit code and error output of the read.
        """
        return self._run_as_root(f"tpm2_nvread -T {self.TCTI} {self.get_nv_handle()} -C o -P hex:{self.WRONG_OWNER_AUTH} -s {self.PASSPHRASE_SIZE} 2>&1 >/dev/null")

    def get_lockout_counter(self) -> int:
        """Read the TPM dictionary-attack lockout counter.

        Returns:
            int: Current value of TPM2_PT_LOCKOUT_COUNTER.

        Raises:
            KeywordException: If the counter is not in the output.
        """
        result = self._run_as_root(f"tpm2_getcap -T {self.TCTI} properties-variable 2>&1")
        match = re.search(r"lockout_?counter:\s*(?:raw:\s*)?(0x[0-9a-fA-F]+|\d+)", result.get_output(), re.IGNORECASE)
        if result.get_return_code() != 0 or not match:
            raise KeywordException(f"Cannot read the lockout counter: {result.get_output()}")
        return int(match.group(1), 0)

    def clear_lockout_if_raised(self, baseline_counter: int) -> None:
        """Clear the lockout counter if it is higher than a baseline.

        Used as test teardown, so a wrong-auth test leaves the TPM as it found it.

        Args:
            baseline_counter (int): Counter value before the test.
        """
        if self.get_lockout_counter() > baseline_counter:
            get_logger().log_info(f"The lockout counter rose above {baseline_counter}, clearing it")
            result = self._run_as_root(f"tpm2_dictionarylockout -T {self.TCTI} --clear-lockout 2>&1")
            if result.get_return_code() != 0:
                raise KeywordException(f"Cannot clear the lockout counter: {result.get_output()}")

    def is_current_user_root_or_in_tpm_group(self) -> bool:
        """Check whether the logged-in user is root or belongs to the TPM service group.

        Returns:
            bool: True if the user is root or a member of the tss group.
        """
        uid = self._run_as_user("id -u").get_output().strip()
        groups = self._run_as_user("id -nG").get_output().split()
        return uid == "0" or self.TPM_GROUP in groups

    def try_read_passphrase_as_current_user(self) -> TpmCommandResult:
        """Try to read the passphrase NV index straight from the device node as the logged-in user.

        The owner auth used here is a dummy value, so a success would be a failure of the restriction.

        Returns:
            TpmCommandResult: Exit code and error output of the read.
        """
        return self._run_as_user(f"tpm2_nvread -T device:{self.TPM_RESOURCE_MANAGER_NODE} {self.get_nv_handle()} -C o -P hex:deadbeef -s {self.PASSPHRASE_SIZE} 2>&1 >/dev/null")

    def is_authorization_error(self, result: TpmCommandResult) -> bool:
        """Check whether a failed TPM command was rejected for a wrong authorization value.

        The TPM answers a wrong owner auth with TPM_RC_AUTH_FAIL (0x98e) or TPM_RC_BAD_AUTH (0x9a2),
        depending on the session type. Both mean the same here.

        Args:
            result (TpmCommandResult): Result of the command.

        Returns:
            bool: True if the command failed and the output names an authorization error.
        """
        if result.get_return_code() == 0:
            return False
        return re.search(r"0x98e|0x9a2|AUTH_FAIL|BAD_AUTH|authorization", result.get_output(), re.IGNORECASE) is not None

    def is_permission_denied(self, result: TpmCommandResult) -> bool:
        """Check whether a failed command was refused by the operating system.

        A missing tool also fails, so the output must name the permission, not just fail.

        Args:
            result (TpmCommandResult): Result of the command.

        Returns:
            bool: True if the command failed with a permission denied error.
        """
        return result.get_return_code() != 0 and "permission denied" in result.get_output().lower()
