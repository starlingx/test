"""Keywords for the LUKS passphrase in TPM owner-auth, backup and upgrade checks."""

import re
import time

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.security.luks_tpm.luks_tpm_keywords import LuksTpmKeywords
from keywords.cloud_platform.security.luks_tpm.objects.tpm_command_result import TpmCommandResult
from keywords.cloud_platform.system.host.system_host_controller_health_keywords import SystemHostControllerHealthKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords


class LuksTpmRecoveryKeywords(LuksTpmKeywords):
    """Keywords that change TPM or owner-auth state, or inspect a backup or an upgrade.

    Commands never put the owner auth on a command line from the test side. Every command here
    that reads it does so on the lab inside a quoted sh -c. Commands must not contain single quotes.
    """

    TRACE_FILE = "/tmp/lfm.trace"
    OWNER_AUTH_SAVE = "/root/tpm_owner_auth.save"
    ROTATED_AUTH_FILE = "/root/tpm_owner_auth.rotated"
    UPGRADE_FLAG = "/etc/platform/.usm_upgrade_in_progress"
    LUKS_DEVICE = "/dev/loop0"
    BACKUP_DIR = "/opt/platform-backup"  # backup location, confirm with dev
    FOREIGN_SIZE = 16
    OWNER_AUTH_ALARM_WORD = "owner"  # the alarm ID is not assigned yet, so the reason text is matched
    OWNER_AUTH_FAULT_PATTERN = "owner.?auth|0x9a2|BAD_AUTH|AUTH_FAIL"

    def validate_destructive_preconditions(self, expected_passphrase_type: str) -> None:
        """Validate that the host can take a test that changes the TPM or the owner auth file and reboots.

        The checks run before anything is changed, so a host that is not ready stops the test instead of being damaged by it.
        The connection of this object must be the one to the active controller.

        Args:
            expected_passphrase_type (str): Passphrase type the host must record, TPM or HWID.
        """
        SystemHostControllerHealthKeywords(self.ssh_connection).validate_controllers_healthy()
        validate_equals(self.is_tpm_device_node_present(), True, "Validate that the host has a TPM device")
        validate_equals(self.are_tpm_tools_installed(), True, "Validate that the tpm2 tools are installed")
        validate_equals(self.get_owner_auth_file_info().get_size(), self.PASSPHRASE_SIZE, "Validate that the owner auth file exists and holds 32 bytes")
        expected_is_hwid = expected_passphrase_type.upper().startswith("HWID")
        observed = "HWID" if self.is_hwid_passphrase_type() else self.get_passphrase_type()
        validate_equals(observed, "HWID" if expected_is_hwid else expected_passphrase_type, f"Validate that the host records the {expected_passphrase_type} passphrase type")

    def _owner_auth_hex(self) -> str:
        """Get the shell text that reads the owner auth file as hex on the lab.

        Returns:
            str: A command substitution, never expanded on the test side.
        """
        return f'$(od -An -v -tx1 {self.OWNER_AUTH_FILE} | tr -d " \\n")'

    def count_journal_lines(self, pattern: str, current_boot_only: bool = True) -> int:
        """Count the luks-fs-mgr journal lines that match a pattern.

        Args:
            pattern (str): Extended regular expression, case insensitive, without single quotes.
            current_boot_only (bool): True to look at the current boot only.

        Returns:
            int: Number of matching lines.

        Raises:
            KeywordException: If the journal cannot be read.
        """
        boot = "-b " if current_boot_only else ""
        result = self._run_as_root(f'journalctl -u {self.SERVICE_NAME} {boot}--no-pager 2>&1 | grep -ciE "{pattern}"')
        digits = re.findall(r"^\s*(\d+)\s*$", result.get_output(), re.MULTILINE)
        if not digits:
            raise KeywordException(f"Cannot read the {self.SERVICE_NAME} journal: {result.get_output()}")
        return int(digits[-1])

    def count_keyslots_on_device(self) -> int:
        """Count the keyslots in the LUKS header of the backing file, which works while the volume is closed.

        Returns:
            int: Number of LUKS2 keyslots.

        Raises:
            KeywordException: If the header cannot be read.
        """
        result = self._run_as_root(f"cryptsetup luksDump {self.LUKS_DEVICE} 2>&1")
        if result.get_return_code() != 0:
            raise KeywordException(f"cryptsetup luksDump {self.LUKS_DEVICE} failed: {result.get_output()}")
        return len(re.findall(r"^ {2}\d+: luks2\s*$", result.get_output(), re.MULTILINE))

    def has_owner_auth_alarm(self, active_ssh: SSHConnection) -> bool:
        """Check whether an alarm about the TPM owner auth is raised.

        Args:
            active_ssh (SSHConnection): SSH connection to the active controller.

        Returns:
            bool: True if an alarm reason names the owner auth.
        """
        alarms = AlarmListKeywords(active_ssh).alarm_list()
        return any(self.OWNER_AUTH_ALARM_WORD in alarm.get_reason_text().lower() for alarm in alarms)

    def reboot_host_and_wait(self, active_ssh: SSHConnection, host_name: str, available: bool = True, timeout: int = 1800) -> bool:
        """Reboot the host this object is connected to and wait for it to come back.

        Args:
            active_ssh (SSHConnection): SSH connection to the active controller, used to watch the host.
            host_name (str): Name of the host to reboot.
            available (bool): True to wait for unlocked, enabled and available, False to wait only for the uptime to reset.
            timeout (int): Seconds to wait.

        Returns:
            bool: True if the host rebooted, and is available when that was asked.
        """
        host_list = SystemHostListKeywords(active_ssh)
        prev_uptime = host_list.get_uptime(host_name)
        SystemHostRebootKeywords(self.ssh_connection).host_graceful_reboot_no_wait()
        if available:
            return SystemHostRebootKeywords(active_ssh).wait_for_force_reboot(host_name, prev_uptime, timeout)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if host_list.get_uptime(host_name) < prev_uptime:
                    return True
            except Exception as error:  # the host is down while it reboots
                get_logger().log_info(f"Waiting for {host_name} to report an uptime: {error}")
            time.sleep(10)
        return False

    def trace_cryptsetup_calls(self, seconds: int = 20) -> tuple[int, int]:
        """Trace the programs luks-fs-mgr starts, while a SIGUSR1 triggers its work.

        The trigger is a guess, confirm with dev. Only counts are returned, so a leaked passphrase never reaches the log.

        Args:
            seconds (int): How long to trace.

        Returns:
            tuple[int, int]: Number of cryptsetup calls, and how many of them use --key-file=-.
        """
        pid = "$(pidof luks-fs-mgr)"
        command = f"rm -f {self.TRACE_FILE}; timeout {seconds} strace -f -e trace=execve -s 300 -o {self.TRACE_FILE} -p {pid} 2>/dev/null & sleep 2; kill -USR1 {pid}; wait; " f'grep -c cryptsetup {self.TRACE_FILE}; grep cryptsetup {self.TRACE_FILE} | grep -cF -- "--key-file=-"'
        digits = re.findall(r"^\s*(\d+)\s*$", self._run_as_root(command).get_output(), re.MULTILINE)
        return (int(digits[-2]), int(digits[-1])) if len(digits) >= 2 else (0, 0)

    def count_passphrase_leaks(self) -> int:
        """Count the lines of the trace file and the kernel command line that hold the passphrase.

        Returns:
            int: Number of lines with the passphrase, or -1 if the passphrase could not be read.
        """
        read = f"tpm2_nvread -T {self.TCTI} {self.get_nv_handle()} -C o -P hex:{self._owner_auth_hex()} -s {self.PASSPHRASE_SIZE} | xxd -p -c 64"
        command = f'P=$({read}); if [ -z "$P" ]; then echo -1; else cat {self.TRACE_FILE} /proc/cmdline | grep -cF "$P"; fi'
        digits = re.findall(r"^\s*(-?\d+)\s*$", self._run_as_root(command).get_output(), re.MULTILINE)
        return int(digits[-1]) if digits else -1

    def remove_trace_file(self) -> None:
        """Remove the trace file."""
        self._run_as_root(f"rm -f {self.TRACE_FILE}")

    def count_owner_auth_in_newest_backup(self) -> int:
        """Count the owner auth file entries in the newest backup archive.

        Returns:
            int: Number of archive entries that name the owner auth file.

        Raises:
            KeywordException: If no archive is found or it cannot be listed.
        """
        result = self._run_as_root(f"ls -t {self.BACKUP_DIR}/*.tgz 2>&1 | head -1")
        archive = result.get_output().strip()
        if result.get_return_code() != 0 or not archive.endswith(".tgz"):
            raise KeywordException(f"No backup archive in {self.BACKUP_DIR}: {archive}")
        listing = self._run_as_root(f'tar -tzf {archive} 2>&1 | grep -c "tpm_owner_auth"')
        digits = re.findall(r"^\s*(\d+)\s*$", listing.get_output(), re.MULTILINE)
        if not digits:
            raise KeywordException(f"Cannot list {archive}: {listing.get_output()}")
        return int(digits[-1])

    def define_foreign_nv_index(self) -> TpmCommandResult:
        """Create an NV index at the passphrase handle that luks-fs-mgr did not create.

        Returns:
            TpmCommandResult: Exit code and output of the define and write.
        """
        auth = f"-C o -P hex:{self._owner_auth_hex()}"
        define = f'tpm2_nvdefine -T {self.TCTI} {self.get_nv_handle()} {auth} -s {self.FOREIGN_SIZE} -a "ownerread|ownerwrite"'
        write = f"printf FOREIGN-16-bytes | tpm2_nvwrite -T {self.TCTI} {self.get_nv_handle()} {auth} -i -"
        return self._run_as_root(f"{define} 2>&1 && {write} 2>&1")

    def get_foreign_nv_hash(self) -> str:
        """Get the SHA-256 of the foreign NV index content.

        Returns:
            str: Hex digest, or an empty text if the read failed.
        """
        read = f"tpm2_nvread -T {self.TCTI} {self.get_nv_handle()} -C o -P hex:{self._owner_auth_hex()} -s {self.FOREIGN_SIZE} | sha256sum"
        match = re.search(r"^([0-9a-f]{64})\b", self._run_as_root(read).get_output(), re.MULTILINE)
        return match.group(1) if match else ""

    def undefine_nv_index(self) -> None:
        """Remove the NV index at the passphrase handle. A missing index is not an error."""
        result = self._run_as_root(f"tpm2_nvundefine -T {self.TCTI} -C o -P hex:{self._owner_auth_hex()} {self.get_nv_handle()} 2>&1")
        get_logger().log_info(f"NV index cleanup, exit code {result.get_return_code()}")

    def rotate_owner_auth_without_file(self) -> TpmCommandResult:
        """Change the TPM owner auth and leave the owner auth file stale. The new value is kept in a root-only file.

        Returns:
            TpmCommandResult: Exit code and output of the change.
        """
        command = f"NEW=$(openssl rand -hex 32); (umask 077; echo $NEW > {self.ROTATED_AUTH_FILE}); tpm2_changeauth -T {self.TCTI} -c o -p hex:{self._owner_auth_hex()} hex:$NEW 2>&1"
        return self._run_as_root(command)

    def restore_rotated_owner_auth(self) -> None:
        """Set the TPM owner auth back to the value in the owner auth file. Does nothing if no rotation was made."""
        restore = f"tpm2_changeauth -T {self.TCTI} -c o -p hex:$(cat {self.ROTATED_AUTH_FILE}) hex:{self._owner_auth_hex()} 2>&1"
        command = f"[ -f {self.ROTATED_AUTH_FILE} ] || exit 0; {restore}; rm -f {self.ROTATED_AUTH_FILE}"
        self._run_as_root(command)

    def save_and_truncate_owner_auth_file(self) -> None:
        """Keep a root-only copy of the owner auth file, then empty the file."""
        self._run_as_root(f"cp -p {self.OWNER_AUTH_FILE} {self.OWNER_AUTH_SAVE} && truncate -s 0 {self.OWNER_AUTH_FILE}")

    def restore_owner_auth_file(self) -> None:
        """Put the saved owner auth file back. Does nothing if no copy was saved."""
        self._run_as_root(f"[ -f {self.OWNER_AUTH_SAVE} ] && cp -p {self.OWNER_AUTH_SAVE} {self.OWNER_AUTH_FILE} && rm -f {self.OWNER_AUTH_SAVE}")

    def is_upgrade_flag_present(self) -> bool:
        """Check whether the upgrade-in-progress flag exists.

        Returns:
            bool: True if the flag file exists.
        """
        return self._run_as_user(f"ls {self.UPGRADE_FLAG} 2>&1").get_return_code() == 0

    def send_removal_signal(self) -> None:
        """Send SIGUSR1 to luks-fs-mgr, the trigger of the legacy keyslot removal (trigger: confirm with dev)."""
        self._run_as_root("kill -USR1 $(pidof luks-fs-mgr)")
