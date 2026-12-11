import time

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.host.objects.system_host_object import SystemHostObject
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.upgrade.objects.software_upload_output import SoftwareUploadOutput
from keywords.cloud_platform.upgrade.software_deploy_host_list_keywords import SoftwareDeployHostListKeywords
from keywords.cloud_platform.upgrade.software_deploy_show_keywords import SoftwareDeployShowKeywords
from keywords.cloud_platform.upgrade.software_list_keywords import SoftwareListKeywords


# Known-transient host-rollback failure signatures. 'software deploy host-rollback' on an AIO-DX
# controller has been observed to fail when the target-release agent hooks run
# 'umount /opt/platform' during the rollback and it comes back 'device is busy' (rc 16); the same
# command succeeds on a plain re-issue. The deep cause is logged in the host's software.log as the
# umount/busy line, but what surfaces to this command is the generic wrapper ('host deployment
# failed on <host>', rc 1), so the signatures cover both the wrapper seen at this layer and the
# root-cause text. The retry only fires when the failure text matches one of these; anything else
# (a genuine business rejection or a different error) re-raises immediately instead of costing
# retries x retry_delay.
_TRANSIENT_HOST_ROLLBACK_SIGNATURES = (
    "host deployment failed",
    "device is busy",
    "umount",
    "/opt/platform",
)


class USMKeywords(BaseKeyword):
    """
    Keywords for USM software operations.

    Supports: commands for upgrade and patch management.
    """

    def __init__(self, ssh_connection: SSHConnection):
        self.ssh_connection = ssh_connection
        self.usm_config = ConfigurationManager.get_usm_config()

    def upload_patch_file(self, patch_file_path: str, sudo: bool = False, os_region_name: str = "") -> SoftwareUploadOutput:
        """
        Upload a single patch file using 'software upload'.

        Args:
            patch_file_path (str): Absolute path to a .patch file.
            sudo (bool): Option to pass the command with sudo.
            os_region_name (str): Use Os region name option for upload if it is specified

        Raises:
            KeywordException: On failure to upload.

        Returns:
            SoftwareUploadOutput: Parsed output containing details of the uploaded patch.
        """
        get_logger().log_info(f"Uploading patch file: {patch_file_path}")
        upload_option = ""
        if os_region_name:
            upload_option = f"--os-region-name {os_region_name}"
        base_cmd = f"software {upload_option} upload {patch_file_path}"
        cmd = source_openrc(base_cmd)
        timeout = self.usm_config.get_upload_patch_timeout_sec()
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info("Upload completed:\n" + "\n".join(output))
        return SoftwareUploadOutput(output)

    def upload_patch_dir(self, patch_dir_path: str, sudo: bool = False, os_region_name: str = "") -> None:
        """
        Upload all patches in a directory using 'software upload-dir'.

        Args:
            patch_dir_path (str): Absolute path to a directory of .patch files.
            sudo (bool): Option to pass the command with sudo.
            os_region_name (str): OS region name option for upload if it is specified

        Raises:
            KeywordException: On failure to upload.
        """
        get_logger().log_info(f"Uploading patch directory: {patch_dir_path}")
        upload_option = ""
        if os_region_name:
            upload_option = f"--os-region-name {os_region_name}"
        base_cmd = f"software {upload_option} upload-dir {patch_dir_path}"
        cmd = source_openrc(base_cmd)
        timeout = self.usm_config.get_upload_patch_timeout_sec()
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info("Upload directory completed:\n" + "\n".join(output))

    def show_software_release(self, release_id: str) -> list[str]:
        """
        Show info for a specific release using 'software show'.

        Args:
            release_id (str): ID of the release (e.g., "starlingx-10.0.0")

        Returns:
            list[str]: Raw output lines.

        Raises:
            KeywordException: If release_id is missing or the command fails.
        """
        if not release_id:
            raise KeywordException("Missing release ID for software show")

        get_logger().log_info(f"Showing software release: {release_id}")
        output = self.ssh_connection.send_as_sudo(f"software show {release_id}")
        self.validate_success_return_code(self.ssh_connection)
        return output

    def upload_release(self, iso_path: str, sig_path: str, sudo: bool = False, os_region_name: str = "") -> SoftwareUploadOutput:
        """Upload a full software release using 'software upload'.

        Args:
            iso_path (str): Absolute path to the .iso file.
            sig_path (str): Absolute path to the corresponding .sig file.
            sudo (bool): Option to pass the command with sudo.
            os_region_name (str): Use Os region name option for upload if it is specified.

        Returns:
            SoftwareUploadOutput: Parsed output of the software upload command.

        Raises:
            KeywordException: On failure to upload.
        """
        get_logger().log_info(f"Uploading software release: ISO={iso_path}, SIG={sig_path}")
        upload_option = ""
        if os_region_name:
            upload_option = f"--os-region-name {os_region_name}"
        base_cmd = f"software {upload_option} upload {iso_path} {sig_path}"
        if iso_path.startswith("/scratch"):
            base_cmd += " --local"
        cmd = source_openrc(base_cmd)
        timeout = self.usm_config.get_upload_release_timeout_sec()
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        get_logger().log_info("Release upload completed:\n" + "\n".join(output))
        return SoftwareUploadOutput(output)

    def upload_and_verify_patch_file(self, patch_file_path: str, expected_release_id: str, timeout: int, poll_interval: int, sudo: bool = False, os_region_name: str = "") -> SoftwareUploadOutput:
        """Upload a patch and verify that it becomes available.

        This method is used for USM patching operations. It uploads a `.patch` file
        using `software upload` and polls for the corresponding release ID to appear
        with state "available" using `software show`.

        Args:
            patch_file_path (str): Absolute path to the `.patch` file.
            expected_release_id (str): Expected release ID after patch upload.
            timeout (int): Maximum number of seconds to wait for the release to appear.
            poll_interval (int): Interval (in seconds) between poll attempts.
            sudo (bool): Option to pass the command with sudo.
            os_region_name (str): Use Os region name option for upload if it is specified

        Raises:
            KeywordException: If upload fails or release does not become available in time.

        Returns:
            SoftwareUploadOutput: Parsed output from the upload command.
        """
        upload_output = self.upload_patch_file(patch_file_path, sudo, os_region_name=os_region_name)

        validate_equals_with_retry(
            function_to_execute=lambda: SoftwareListKeywords(self.ssh_connection).get_software_list(sudo=True).get_release_state_by_release_name(expected_release_id),
            expected_value="available",
            validation_description=f"Wait for patch release {expected_release_id} to become available",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )
        return upload_output

    def upload_and_verify_release(self, iso_path: str, sig_path: str, expected_release_id: str, timeout: int, poll_interval: int, sudo: bool = False, os_region_name: str = "") -> SoftwareUploadOutput:
        """Upload a software release and verify that it becomes available.

        This method is used for USM upgrade operations. It uploads a `.iso` and `.sig`
        pair using `software upload` and waits for the release ID to appear with
        state "available" using `software show`.

        Args:
            iso_path (str): Absolute path to the `.iso` file.
            sig_path (str): Absolute path to the `.sig` signature file.
            expected_release_id (str): Expected release ID after upload.
            timeout (int): Maximum number of seconds to wait for the release to appear.
            poll_interval (int): Interval (in seconds) between poll attempts.
            sudo (bool): Option to pass the command with sudo.
            os_region_name (str): Use Os region name option for upload if it is specified

        Raises:
            KeywordException: If upload fails or release does not become available in time.

        Returns:
            SoftwareUploadOutput: Parsed output from the upload command.
        """
        upload_output = self.upload_release(iso_path, sig_path, sudo, os_region_name)

        validate_equals_with_retry(
            function_to_execute=lambda: SoftwareListKeywords(self.ssh_connection).get_software_list(sudo=True).get_release_state_by_release_name(expected_release_id),
            expected_value="available",
            validation_description=f"Wait for release {expected_release_id} to become available",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )
        return upload_output

    def software_deploy_delete(self, sudo: bool = False, only_if_present: bool = False) -> str:
        """
        This method executed the command 'software deploy delete'

        Args:
            sudo (bool): flag to check if it needs to be run as sudo.
            only_if_present (bool): when True, checks 'software deploy show' first
                and skips the delete (returning an empty string) if there is no
                active deploy, instead of calling the CLI unconditionally and
                relying on validate_success_return_code's AssertionError to signal
                "nothing to delete". Defaults to False so existing callers are
                unaffected.

        Returns:
            str: output (empty string when only_if_present=True and there was
                nothing to delete).
        """
        if only_if_present:
            deploy_show = SoftwareDeployShowKeywords(self.ssh_connection).get_software_deploy_show().get_software_deploy_show()
            if deploy_show is None:
                get_logger().log_info("No active deploy to delete, skipping")
                return ""
            get_logger().log_info("Deleting active deploy")

        timeout = self.usm_config.get_deploy_delete_timeout_sec()
        base_cmd = "software deploy delete"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = "".join(output)
        return output

    def software_deploy_abort(self, sudo: bool = False, validate_success: bool = True) -> str:
        """
        Execute the command 'software deploy abort'.

        Transitions an in-progress deploy toward rollback:
            - from host-done                    -> 'host-rollback'
            - from activate-done                -> 'activate-rollback-pending'
        Abort is REJECTED from the 'activate' (in-progress) state, so callers
        that expect a rejection should pass validate_success=False and inspect
        the returned output.

        Args:
            sudo (bool): flag to check if it needs to be run as sudo.
            validate_success (bool): when True (default) assert the command
                succeeded; set False when a rejection is expected.

        Returns:
            str: software deploy abort output.
        """
        timeout = self.usm_config.get_deploy_activate_timeout_sec()
        base_cmd = "software deploy abort"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        if validate_success:
            self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        return output[-1] if output else ""

    def software_deploy_activate_rollback(self, sudo: bool = False) -> str:
        """
        Execute the command 'software deploy activate-rollback'.

        Reverses activation after an abort from 'activate-done'
        (activate-rollback-pending -> proceeds toward host-rollback).

        Args:
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: software deploy activate-rollback output.
        """
        timeout = self.usm_config.get_deploy_activate_timeout_sec()
        base_cmd = "software deploy activate-rollback"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        return "".join(output)

    def software_deploy_host_rollback(self, host: str, sudo: bool = False, lock_unlock: bool = False, exclude_alarm_ids: list[str] = None, retries: int = 0, retry_delay: int = 30) -> str:
        """
        Execute the command 'software deploy host-rollback <host>'.

        Reboot-required patches / upgrades need the host locked before the
        rollback and unlocked afterwards (the unlock reboots it into N-1). In
        service patches do not require any lock/unlock. The caller controls this
        via 'lock_unlock':

        - lock_unlock=False (default): run only 'software deploy host-rollback
          <host>'. Use for in-service patches, or when the caller manages the
          host lock/unlock itself.
        - lock_unlock=True: system host-lock <host> -> software deploy
          host-rollback <host> -> system host-unlock <host> (host reboots into
          N-1). Use for reboot-required patches / upgrades.

        By default (retries=0) the host-rollback command is run once, which is
        what every existing caller relies on. A caller driving a multi-host
        upgrade/rollback can opt in to retrying a TRANSIENT host-rollback
        failure (observed on an AIO-DX controller rollback as the agent_hooks
        'umount /opt/platform: device is busy' race, which succeeds on a plain
        re-issue of the same command) by passing retries > 0. The opt-in is
        additive: with retries=0 the behaviour and exceptions are exactly as
        before for all other callers.

        Args:
            host (str): host to roll back.
            sudo (bool): flag to check if it needs to be run as sudo.
            lock_unlock (bool): when True, lock the host before and unlock it
                after the rollback (reboot-required flow).
            exclude_alarm_ids (list[str]): alarm IDs to ignore on unlock; only
                used when lock_unlock is True.
            retries (int): extra attempts to make if the host-rollback command
                fails transiently. 0 (default) preserves the single-attempt,
                no-retry behaviour.
            retry_delay (int): seconds to wait between attempts when retries > 0.

        Returns:
            str: software deploy host-rollback output.
        """
        lock_keywords = SystemHostLockKeywords(self.ssh_connection) if lock_unlock else None
        if lock_unlock:
            lock_keywords.lock_host(host)

        output = self._run_host_rollback_with_retries(host, sudo, retries, retry_delay)

        if lock_unlock:
            lock_keywords.unlock_host(host, exclude_alarm_ids=exclude_alarm_ids)

        return output[-1] if output else ""

    def _run_host_rollback_with_retries(self, host: str, sudo: bool, retries: int, retry_delay: int) -> list[str]:
        """
        Issue 'software deploy host-rollback <host>', optionally retrying a known transient failure.

        Factored out so the lock/unlock contract of the caller is unchanged while the bare
        host-rollback command can be retried when the caller opts in (retries > 0). Only a failure
        whose text matches a known-transient host-rollback signature is retried; any other failure
        (a genuine rejection or an unrelated error) re-raises immediately so a real failure surfaces
        at once instead of costing retries x retry_delay.

        Args:
            host (str): host to roll back.
            sudo (bool): run the command with sudo.
            retries (int): extra attempts on a known-transient failure (0 = single attempt).
            retry_delay (int): seconds between attempts.

        Returns:
            list[str]: the stripped, non-empty output lines of the successful attempt.

        Raises:
            Exception: the last failure when all attempts are exhausted, or immediately if the
                failure is not a known-transient one.
        """
        timeout = self.usm_config.get_deploy_host_timeout_sec()
        cmd = source_openrc(f"software deploy host-rollback {host}")
        attempts = retries + 1
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                if sudo:
                    output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
                else:
                    output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
                self.validate_success_return_code(self.ssh_connection)
                return [line.strip() for line in output if line.strip()]
            except Exception as error:  # noqa: BLE001 - only a known-transient host-rollback failure is retried
                last_error = error
                is_last_attempt = attempt >= attempts
                if is_last_attempt or not self._is_transient_host_rollback_error(error):
                    raise
                get_logger().log_info(
                    f"[host-rollback-retry] 'software deploy host-rollback {host}' failed on attempt "
                    f"{attempt}/{attempts} ({error}); retrying in {retry_delay}s - matches a known "
                    f"transient agent-side host-rollback error that clears on a re-issue."
                )
                time.sleep(retry_delay)
        raise last_error

    @staticmethod
    def _is_transient_host_rollback_error(error: Exception) -> bool:
        """Return True when a host-rollback failure matches a known-transient signature.

        Args:
            error (Exception): the failure raised by the host-rollback attempt.

        Returns:
            bool: True if the error text matches a known-transient host-rollback signature and is
                therefore safe to retry; False for any other error (retry would just delay a real
                failure).

        """
        text = str(error).lower()
        return any(signature in text for signature in _TRANSIENT_HOST_ROLLBACK_SIGNATURES)

    def delete_deploy_if_in_progress(self, sudo: bool = False) -> bool:
        """Best-effort delete of a lingering software deploy for cleanup.

        Intended for teardown/cleanup. Follows the "check first, then act" pattern:
        reads 'software deploy show' and only runs 'software deploy delete' when a
        deploy record is present. Clearing the deploy is what removes the 900.023
        "Software release deploy in progress" alarm that an aborted/rolled-back
        VIM sw-deploy-strategy leaves behind at the software layer (the VIM
        strategy delete does not clear it). It also must run before a release can
        be deleted, since 'software delete' is rejected while a deploy exists.

        Unlike software_deploy_delete(), it does not raise on a non-zero return
        code; it logs and returns False so cleanup stays loud-in-logs but does not
        fail. This mirrors delete_release_if_deletable().

        Args:
            sudo (bool): Flag to check if the commands should be run as sudo.

        Returns:
            bool: True if there was no deploy to delete or the deploy was deleted;
                False if a delete was attempted but the platform reported a failure.
        """
        deploy_show = SoftwareDeployShowKeywords(self.ssh_connection).get_software_deploy_show(sudo=sudo).get_software_deploy_show()
        if deploy_show is None:
            get_logger().log_info("No software deploy in progress; nothing to delete")
            return True

        get_logger().log_info(f"Software deploy in progress (state='{deploy_show.get_state()}'); deleting it to clear the deploy and its 900.023 alarm")
        try:
            self.software_deploy_delete(sudo=sudo)
            get_logger().log_info("Deleted the in-progress software deploy")
            return True
        except AssertionError as e:
            # The deploy exists but 'software deploy delete' failed (non-zero
            # return code) - outside the test's control. Log it and continue
            # rather than aborting cleanup; the deploy is left for manual/next-run
            # removal.
            get_logger().log_warning(f"Best-effort 'software deploy delete' failed; leaving the deploy in place and continuing. Error: {e}")
            return False

    def software_delete(self, release: str, sudo: bool = False, os_region_name: str = "") -> str:
        """
        This method executed the command 'software delete <release>'

        Args:
            release (str): release to be deleted
            sudo (bool): flag to check if it needs to be run as sudo.
            os_region_name (str): Use Os region name option for delete if it is specified

        Returns:
            str: software delete output
        """
        timeout = self.usm_config.get_software_delete_timeout_sec()
        region_option = f"--os-region-name {os_region_name} " if os_region_name else ""
        base_cmd = f"software {region_option}delete {release}"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        return "\n".join(line.strip() for line in output)

    def delete_release_if_deletable(self, release: str, sudo: bool = False) -> bool:
        """Best-effort delete of a release for cleanup, tolerating non-fatal failures.

        Intended for teardown/cleanup where a failure to remove a release must not
        abort the rest of the cleanup. Follows the "check first, then act" pattern:
        it reads the release state from 'software list' and only attempts
        'software delete' when the release is in the deletable 'available' state
        (uploaded but not deployed). Unlike software_delete(), it does not raise on
        a non-zero return code; instead it logs and returns False so callers stay
        loud-in-logs but do not fail.

        This mirrors the tolerant, bool-returning delete pattern used by
        SwManagerSwDeployStrategyKeywords.get_sw_deploy_strategy_delete().

        Args:
            release (str): Release to delete (e.g. "starlingx-26.10.0").
            sudo (bool): Flag to check if 'software list' should be run as sudo.

        Returns:
            bool: True if the release was deleted or was already absent/not in a
                deletable state (nothing to do); False if a delete was attempted
                but the platform reported a failure.
        """
        release_state = SoftwareListKeywords(self.ssh_connection).get_software_list(sudo=sudo).get_release_state_by_release_name(release)
        get_logger().log_info(f"Release {release} current state: '{release_state}'")

        # 'software delete' only succeeds when the release is 'available' (uploaded
        # but not deployed). In any other state - deployed/deploying/committed/
        # removing, or absent ('' / 'unavailable') - the release is either not
        # deletable ("not ready to be deleted") or nothing to delete, so skip.
        if release_state != "available":
            get_logger().log_info(f"Release {release} is not in a deletable state ('{release_state}'); nothing to delete")
            return True

        try:
            self.software_delete(release, sudo=sudo)
            get_logger().log_info(f"Deleted release {release}")
            return True
        except AssertionError as e:
            # The release looked deletable but the platform 'software delete'
            # command failed (non-zero return code). This is outside the test's
            # control - e.g. a transient "not ready to be deleted" window or a
            # platform-side error such as "Error deleting release ...: name
            # 'utils' is not defined". Log it and continue rather than aborting
            # cleanup; the release is left in place for manual/next-run removal.
            get_logger().log_warning(f"Best-effort delete of release {release} failed; leaving it in place and continuing. Error: {e}")
            return False

    def deploy_start(self, targets: str = "", sudo: bool = False) -> str:
        """
        Execute 'software deploy start [targets]'.

        Targets are resolved from the USM config metapackages field:
        - list of metapackages → 'software deploy start pkg1 pkg2 ...'
        - "All" + release_id   → 'software deploy start <release_id>'
        - otherwise            → 'software deploy start'

        Args:
            targets (str): Space-separated targets string. If empty, resolved from config.
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: software deploy start output
        """
        if not targets:
            metapackages = self.usm_config.get_metapackages()
            release_ids = self.usm_config.get_to_release_ids()
            if isinstance(metapackages, list):
                targets = " ".join(metapackages)
            else:
                targets = release_ids[0] if release_ids else ""
        timeout = self.usm_config.get_deploy_start_timeout_sec()
        snapshot_flag = " --options snapshot=true" if self.usm_config.get_snapshot() else ""
        pre_upgrade_deploy_flag = " --pre-upgrade-deploy" if self.usm_config.get_pre_upgrade_deploy() else ""
        base_cmd = f"software deploy start{snapshot_flag}{pre_upgrade_deploy_flag} {targets}"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        output = output[-1] if output else ""
        return output

    def deploy_start_with_error(self, targets: str = "", sudo: bool = False) -> str:
        """Execute 'software deploy start' expecting a rejection error.

        Sends the command and validates a non-zero return code, returning
        the raw output for error message validation in negative tests.

        Args:
            targets (str): Space-separated targets string. If empty, resolved from config.
            sudo (bool): Flag to check if it needs to be run as sudo.

        Returns:
            str: Raw command output containing the error message.
        """
        if not targets:
            metapackages = self.usm_config.get_metapackages()
            release_ids = self.usm_config.get_to_release_ids()
            if isinstance(metapackages, list):
                targets = " ".join(metapackages)
            else:
                targets = release_ids[0] if release_ids else ""
        timeout = self.usm_config.get_deploy_start_timeout_sec()
        snapshot_flag = " --options snapshot=true" if self.usm_config.get_snapshot() else ""
        base_cmd = f"software deploy start{snapshot_flag} {targets}"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_cmd_rejection_return_code(self.ssh_connection)
        return "\n".join(line.strip() for line in output if line.strip())

    def wait_for_deploy_state(self, expected_deploy_state: str, timeout: int = 6000) -> bool:
        """
        Method to wait for desired state in deploy show

        A failed read is retried within the existing timeout rather than ending the wait. The read
        asserts a zero return code, so a transient failure raises instead of returning, and
        'software deploy show' has been observed returning non-zero while the platform restarts
        services around an activate-rollback - once in 233 reads on one run, which abandoned a wait
        whose state arrived moments later. A read that keeps failing is bounded by the timeout.

        Args:
            expected_deploy_state (str): Desired state in the deploy show output for the specified release.
            timeout (int): Timeout value to wait for the deploy state to match specified value.

        Returns:
            bool: True / False
        """
        deploy_show = SoftwareDeployShowKeywords(self.ssh_connection)
        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                deploy_state = deploy_show.get_software_deploy_show().get_software_deploy_show().get_state()
            except Exception as read_error:  # noqa: BLE001 - a failed read is not evidence of a deploy state
                get_logger().log_info(f"Could not read the deploy state, retrying within the timeout: {read_error}")
                time.sleep(5)
                continue
            get_logger().log_info(f"Currently deploy state:{deploy_state} ")
            if deploy_state == expected_deploy_state:
                get_logger().log_info(f"Deploy state updated as {deploy_state}")
                return True
            elif "failed" in deploy_state:
                break
            time.sleep(5)
        return False

    def wait_for_deploy_host_list_state(self, expected_deploy_state: str, timeout: int = 600) -> bool:
        """
        Method to wait for desired state in deploy host-list

        Args:
            expected_deploy_state (str): Desired state in the deploy host-list output for the specified release.
            timeout (int): Timeout value to wait for the deploy state to match specified value.

        Returns:
            bool: True / False
        """

        def check_host_state() -> str:
            """
            Checks if all hosts reached desired state.

            Returns:
                str: A message indicating whether the hosts reached desired state.
            """
            host_list = deploy_host_list_kw.get_software_deploy_host_list().get_host_list()
            for host in host_list:
                hostname = host.get_host()
                host_state = deploy_host_list_kw.get_software_deploy_host_list().get_state_by_host(hostname)
                if "failed" in host_state:
                    return "failed"
                get_logger().log_info(f"Currently {hostname} in state:{host_state} ")

            if deploy_host_list_kw.get_software_deploy_host_list().are_all_hosts_in_state(expected_deploy_state):
                get_logger().log_info(f"Deploy state updated as {expected_deploy_state}")
                return "success"

            return "continue waiting"

        deploy_host_list_kw = SoftwareDeployHostListKeywords(self.ssh_connection)
        validate_equals_with_retry(
            function_to_execute=check_host_state,
            expected_value="success",
            validation_description=f"Deploy state updated as {expected_deploy_state}",
            timeout=timeout,
        )

    def software_deploy_host(self, host: str, sudo: bool = False) -> str:
        """
        This method executed the command 'software deploy host <host>'

        Args:
            host (str): host do be deployed
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: software deploy host result output
        """
        timeout = self.usm_config.get_deploy_host_timeout_sec()
        base_cmd = f"software deploy host {host}"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        output = output[-1] if output else ""
        return output

    def software_deploy_activate(self, sudo: bool = False) -> str:
        """
        This method executed the command 'software deploy activate'

        Args:
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: software deploy activate output
        """
        timeout = self.usm_config.get_deploy_activate_timeout_sec()
        base_cmd = "software deploy activate"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        output = output[-1] if output else ""
        return output

    def _send_deploy_command(self, base_cmd: str, timeout: int, sudo: bool) -> str:
        """Run a 'software deploy' command and return its last non-empty output line.

        The recovery verbs below all follow the same shape: source openrc, send with or without
        sudo using the configured timeout, assert the return code, then reduce the output to its
        final line. Keeping that in one place means the individual verbs read as just their
        command and their timeout.

        Args:
            base_cmd (str): the command to run, e.g. "software deploy abort".
            timeout (int): command and reconnect timeout in seconds.
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: the last non-empty line of the command output, or "" when there is none.
        """
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        return output[-1] if output else ""

    def active_controller_host_upgrade(self) -> SystemHostObject:
        """
        This method returns the active controller host object for upgrade flows.

        Returns:
            SystemHostObject: active controller host object
        """
        system_host_list_keywords = SystemHostListKeywords(self.ssh_connection)
        return system_host_list_keywords.get_active_controller()

    def standby_controller_host_upgrade(self) -> SystemHostObject | None:
        """
        This method returns the standby controller host object for upgrade flows. If it exists, otherwise None.

        Returns:
            SystemHostObject | None:  standby controller host object or None
        """
        system_host_list_keywords = SystemHostListKeywords(self.ssh_connection)
        output = system_host_list_keywords.get_system_host_with_extra_column(["capabilities"])
        for host in output.system_hosts:
            caps = host.get_capabilities()
            if caps and caps.get_personality() == "Controller-Standby":
                return host
        return None

    def storage_host_upgrade_list(self) -> list[SystemHostObject]:
        """
        This method returns the list of storage nodes sorted alphabetically by hostname, or an empty list if none exist.

        Returns:
            list[SystemHostObject]: Sorted (by hostname) list of storage node objects
        """
        system_host_list_keywords = SystemHostListKeywords(self.ssh_connection)
        output = system_host_list_keywords.get_system_host_with_extra_column(["capabilities"])
        return sorted((h for h in output.system_hosts if h.get_personality() == "storage"), key=lambda h: h.get_host_name())

    def computes_host_upgrade_list(self) -> list[SystemHostObject]:
        """
        This method returns the list of compute nodes sorted alphabetically by hostname, or an empty list if none exist.

        Returns:
            list[SystemHostObject]: Sorted (by hostname) list of compute node objects
        """
        system_host_list_keywords = SystemHostListKeywords(self.ssh_connection)
        output = system_host_list_keywords.get_system_host_with_extra_column(["capabilities"])
        return sorted((h for h in output.system_hosts if h.get_personality() == "worker"), key=lambda h: h.get_host_name())

    def deploy_host_upgrade_order(self) -> list[str]:
        """
        This method returns the ordered list of hostnames to be used for 'software deploy host' operations.

        Order rules:
        - Standby controller (if exists)
        - Active controller
        - Storage nodes (alphabetical order)
        - Compute nodes (alphabetical order)

        Returns:
            list[str]: ordered list of hostnames for upgrade flows.
        """
        order: list[str] = []

        # Controllers
        active = self.active_controller_host_upgrade()
        standby = self.standby_controller_host_upgrade()

        if standby is not None:
            order.append(standby.get_host_name())

        order.append(active.get_host_name())

        # Storages (already sorted alphabetically by storage_host_upgrade_list())
        storage_names = [host.get_host_name() for host in self.storage_host_upgrade_list()]
        order.extend(storage_names)

        # Computes (already sorted alphabetically by computes_host_upgrade_list())
        compute_names = [host.get_host_name() for host in self.computes_host_upgrade_list()]
        order.extend(compute_names)

        return order

    def software_deploy_complete(self, sudo: bool = False) -> str:
        """
        This method executed the command 'software deploy complete'

        Args:
            sudo (bool): flag to check if it needs to be run as sudo.

        Returns:
            str: software deploy complete output
        """
        timeout = self.usm_config.get_deploy_complete_timeout_sec()
        base_cmd = "software deploy complete"
        cmd = source_openrc(base_cmd)
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd, command_timeout=timeout, reconnect_timeout=timeout)
        else:
            output = self.ssh_connection.send(cmd, command_timeout=timeout, reconnect_timeout=timeout, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        output = output[-1] if output else ""
        return output

    def system_deploy_init(self, release: str, kube_upgrade: str = "", sudo: bool = False) -> str:
        """Execute 'software system-deploy init <release> --kube-upgrade <version>'.

        Initializes a combined Platform & K8S upgrade by creating a system-deploy entity,
        taking an LVM snapshot, and raising the upgrade-in-progress alarm.

        Args:
            release (str): Target release ID (e.g., "starlingx-26.09.0").
            kube_upgrade (str): Target Kubernetes version (e.g., "v1.35.1").
            sudo (bool): Flag to run as sudo.

        Returns:
            str: Command output.

        Raises:
            KeywordException: If the command returns a non-zero exit code.
        """
        base_cmd = f"software system-deploy init {release}"
        if kube_upgrade:
            base_cmd += f" --kube-upgrade {kube_upgrade}"
        cmd = source_openrc(base_cmd)
        get_logger().log_info(f"Executing system-deploy init: release={release}, kube_upgrade={kube_upgrade}")
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd)
        else:
            output = self.ssh_connection.send(cmd, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        return "\n".join(output)

    def system_deploy_init_with_error(self, release: str, kube_upgrade: str = "", sudo: bool = False) -> str:
        """Execute 'software system-deploy init' expecting a rejection error.

        Sends the command and validates a non-zero return code, returning
        the raw output for error message validation in negative tests.

        Args:
            release (str): Target release ID (e.g., "starlingx-26.10.0").
            kube_upgrade (str): Target Kubernetes version (e.g., "v1.35.7").
            sudo (bool): Flag to run as sudo.

        Returns:
            str: Raw command output containing the error message.
        """
        base_cmd = f"software system-deploy init {release}"
        if kube_upgrade:
            base_cmd += f" --kube-upgrade {kube_upgrade}"
        cmd = source_openrc(base_cmd)
        get_logger().log_info(f"Executing system-deploy init (expecting error): release={release}, kube_upgrade={kube_upgrade}")
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd)
        else:
            output = self.ssh_connection.send(cmd, get_pty=True)
        self.validate_cmd_rejection_return_code(self.ssh_connection)
        return "\n".join(line.strip() for line in output if line.strip())

    def system_deploy_show(self, sudo: bool = False) -> str:
        """Execute 'software system-deploy show'.

        Shows the current system-deploy entity state including target release,
        target K8S version, and deploy state.

        Args:
            sudo (bool): Flag to run as sudo.

        Returns:
            str: Command output.

        Raises:
            KeywordException: If the command returns a non-zero exit code.
        """
        base_cmd = "software system-deploy show"
        cmd = source_openrc(base_cmd)
        get_logger().log_info("Executing system-deploy show")
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd)
        else:
            output = self.ssh_connection.send(cmd, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        return "\n".join(output)

    def system_deploy_delete(self, sudo: bool = False) -> str:
        """Execute 'software system-deploy delete'.

        Deletes the system-deploy entity, removes the LVM snapshot,
        and clears the upgrade-in-progress alarm.

        Args:
            sudo (bool): Flag to run as sudo.

        Returns:
            str: Command output.

        Raises:
            KeywordException: If the command returns a non-zero exit code.
        """
        base_cmd = "software system-deploy delete"
        cmd = source_openrc(base_cmd)
        get_logger().log_info("Executing system-deploy delete")
        if sudo:
            output = self.ssh_connection.send_as_sudo(cmd)
        else:
            output = self.ssh_connection.send(cmd, get_pty=True)
        self.validate_success_return_code(self.ssh_connection)
        output = [line.strip() for line in output if line.strip()]
        return "\n".join(output)
