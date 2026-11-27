import time
from typing import List, Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.prompt_response import PromptResponse
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.backup_restore.system_restore_complete_keywords import SystemRestoreCompleteKeywords
from keywords.cloud_platform.command_wrappers import oidc_auth_wrap, source_openrc
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_show_keywords import DcManagerSubcloudShowKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_state_watcher_keywords import BACKUP_IN_PROGRESS_STATES, RESTORE_IN_PROGRESS_STATES, DcManagerSubcloudStateWatcherKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_update_keywords import DcManagerSubcloudUpdateKeywords
from keywords.cloud_platform.rest.dcmanager.get_subcloud_keywords import GetSubcloudKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_reinstall_keywords import SystemHostReinstallKeywords
from keywords.cloud_platform.kpi.dc_kpi_recorder_keywords import DcKpiRecorderKeywords
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager, CloudPlatformVersionManagerClass
from keywords.files.file_keywords import FileKeywords
from keywords.server.power_keywords import PowerKeywords

from config.configuration_manager import ConfigurationManager
from config.lab.objects.lab_type_enum import LabTypeEnum

CENTRAL_BACKUP_PATH = "/opt/dc-vault/backups/"
LOCAL_BACKUP_PATH = "/opt/platform-backup/backups/"
COMPLETE_CENTRAL_STATUS = "complete-central"
COMPLETE_LOCAL_STATUS = "complete-local"
BACKUP_FAILED_STATUS = "failed"
BACKUP_PREP_FAILED_STATUS = "backup-prep-failed"
RESTORE_COMPLETE_STATUS = "complete"
# Terminal deploy_status values for a factory restore. Reaching one means the
# restore finished, not that it worked: dcmanager can report 'install-failed'
# on a no-SEL BMC even when it succeeded, so the subcloud itself is checked.
FACTORY_RESTORE_TERMINAL_STATES = ["factory-restore-complete", "install-failed", "restore-failed"]
# A duplex install-based restore only brings back controller-0; controller-1 is reinstalled afterwards.
DUPLEX_RESTORE_STANDBY_CONTROLLER = "controller-1"
STANDBY_REINSTALL_TIMEOUT = 3600
# 750.006: automatic configuration is pending during restore, which would otherwise block the unlock.
RESTORE_UNLOCK_EXCLUDED_ALARMS = ["750.006"]


class DcManagerSubcloudBackupKeywords(BaseKeyword):
    """
    This class contains all the keywords related to the 'dcmanager subcloud-backup <create/delete>' command.
    """

    def __init__(self, ssh_connection: SSHConnection, use_oidc: bool = False):
        """
        Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target system.
            use_oidc (bool): If True, use OIDC authentication instead of source_openrc.
        """
        self.ssh_connection = ssh_connection
        self.use_oidc = use_oidc

    def _wrap_command(self, cmd: str) -> str:
        """Wrap a dcmanager command with the appropriate auth method.

        Args:
            cmd (str): Raw dcmanager command.

        Returns:
            str: Command wrapped with either source_openrc or OIDC auth.
        """
        if self.use_oidc:
            return oidc_auth_wrap(cmd)
        return source_openrc(cmd)

    def get_backup_path(self, subcloud_name: str, release: str, local_only: bool = False) -> str:
        """
        Generate the backup path for a given subcloud and release.

        Args:
            subcloud_name (str): The name of the subcloud.
            release (str): The release version associated with the backup.
            local_only (bool, optional): If True, returns the local subcloud backup path;
                                        otherwise, returns the central cloud backup path. Defaults to False.

        Returns:
            str: The full backup path based on the given parameters.
        """
        if local_only:
            return f"/opt/platform-backup/backups/{release}/"

        return f"/opt/dc-vault/backups/{subcloud_name}/{release}/"

    # fmt: off
    def create_subcloud_backup_expect_fail(
        self,
        sysadmin_password: str,
        con_ssh: SSHConnection,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        backup_yaml: Optional[str] = None,
        group: Optional[str] = None,
        registry: bool = False,
        subcloud_list: Optional[list] = None,
        expect_cmd_rejection: Optional[bool] = False,
        expected_statuses: Optional[List[str]] = None,
    ) -> None:
        # fmt: on
        """
        Runs backup creation command expecting it to fail.

        Args:
            sysadmin_password (str): Subcloud sysadmin password needed for backup creation.
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            subcloud (Optional[str]): The name of the subcloud to backup. Defaults to None.
            local_only (bool): If True, backup will be stored only in the subcloud. Defaults to False.
            backup_yaml (Optional[str]): path to use the yaml file. Defaults to None.
            group (Optional[str]): Subcloud group name to create backup. Defaults to None.
            registry (bool): Option to add the registry backup in the same task. Defaults to False.
            subcloud_list (Optional[list]): List of subcloud names when backing up a group. Defaults to None.
            expect_cmd_rejection (Optional[bool]): Expect backup command to be rejected if True. Default to False
            expected_statuses (Optional[List[str]]): Backup statuses accepted as the expected failure. Defaults to ["failed"].

        Returns:
            None:
        """
        # Command construction
        cmd = f"dcmanager subcloud-backup create --sysadmin-password {sysadmin_password}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if local_only:
            cmd += " --local-only"
        if backup_yaml:
            cmd += f" --backup-values {backup_yaml}"
        if group:
            cmd += f" --group {group}"
        if registry:
            cmd += " --registry-images"

        self.ssh_connection.send(self._wrap_command(cmd))
        if expect_cmd_rejection:
            rejected = self.validate_cmd_rejection_return_code(self.ssh_connection)
            validate_equals(rejected, True, "Validate backup command was rejected.")

        else:
            self.validate_success_return_code(self.ssh_connection)
            if group:
                for subcloud_name in subcloud_list:
                    ssh_connection = LabConnectionKeywords().get_subcloud_ssh(subcloud_name) if local_only else con_ssh

                    self.wait_for_backup_failure(ssh_connection, subcloud_name, expected_statuses=expected_statuses)

            else:
                self.wait_for_backup_failure(con_ssh, subcloud, expected_statuses=expected_statuses)

    def wait_for_backup_failure(
        self,
        con_ssh: SSHConnection,
        subcloud: Optional[str],
        check_interval: int = 30,
        timeout: int = 300,
        expected_statuses: Optional[List[str]] = None,
    ) -> None:
        """
        Waits for backup operation to fail

        Args:
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            subcloud (Optional[str]): The name of the subcloud to check.
            check_interval (int): Time interval (in seconds) to check for file creation. Defaults to 30.
            timeout (int): Maximum time (in seconds) to wait for file creation. Defaults to 120.
            expected_statuses (Optional[List[str]]): Backup statuses accepted as the expected failure. Defaults to ["failed"].

        Returns:
            None:
        """
        if expected_statuses is None:
            expected_statuses = [BACKUP_FAILED_STATUS]

        def check_for_failure() -> bool:
            """
            Checks if the backup creation has failed.

            Returns:
                bool: True if operation failed, False if didn't.
            """
            bckp_status = DcManagerSubcloudShowKeywords(con_ssh).get_dcmanager_subcloud_show(subcloud_name=subcloud).get_dcmanager_subcloud_show_object().get_backup_status()
            return bckp_status in expected_statuses

        validate_equals_with_retry(function_to_execute=check_for_failure, expected_value=True, validation_description=f"Backup creation failed with status in {expected_statuses}.", timeout=timeout, polling_sleep_time=check_interval)

    # fmt: off
    def create_subcloud_backup(
        self,
        sysadmin_password: str,
        con_ssh: SSHConnection,
        path: Optional[str] = None,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        backup_yaml: Optional[str] = None,
        group: Optional[str] = None,
        registry: bool = False,
        release: Optional[str] = None,
        subcloud_list: Optional[list] = None,
        wait: bool = True,
    ) -> None:
        # fmt: on
        """
        Creates a backup of the specified subcloud.

        Args:
            sysadmin_password (str): Subcloud sysadmin password needed for backup creation.
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            path (Optional[str]): The directory path where the backup file will be checked.
            subcloud (Optional[str]): The name of the subcloud to backup. Defaults to None.
            local_only (bool): If True, backup will be stored only in the subcloud. Defaults to False.
            backup_yaml (Optional[str]): path to use the yaml file. Defaults to None.
            group (Optional[str]): Subcloud group name to create backup. Defaults to None.
            registry (bool): Option to add the registry backup in the same task. Defaults to False.
            release (Optional[str]): Release version required to check backup. Defaults to None.
            subcloud_list (Optional[list]): List of subcloud names when backing up a group. Defaults to None.
            wait (bool): If True, wait for backup completion internally. Set False to trigger only and
                let the caller own the completion wait. Defaults to True.

        Returns:
            None:
        """
        # Command construction
        cmd = f"dcmanager subcloud-backup create --sysadmin-password {sysadmin_password}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if local_only:
            cmd += " --local-only"
        if backup_yaml:
            cmd += f" --backup-values {backup_yaml}"
        if group:
            cmd += f" --group {group}"
        if registry:
            cmd += " --registry-images"

        self.ssh_connection.send(self._wrap_command(cmd))
        self.validate_success_return_code(self.ssh_connection)

        if not wait:
            return

        # Wait on the backup_status reported by 'dcmanager subcloud list' via the
        # general state watcher. It fails fast on a 'failed' status and succeeds on
        # the terminal complete status, rather than polling the on-disk file (which
        # cannot observe a failed backup and would wait out the full timeout).
        complete_state = COMPLETE_LOCAL_STATUS if local_only else COMPLETE_CENTRAL_STATUS
        subclouds_to_watch = subcloud_list if group else [subcloud]
        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_subclouds(
            subcloud_names=subclouds_to_watch,
            field_to_watch="backup_status",
            in_progress_states=BACKUP_IN_PROGRESS_STATES,
            complete_state=complete_state,
        )

    def wait_for_backup_creation(
        self,
        con_ssh: SSHConnection,
        path: str,
        subcloud: Optional[str],
        check_interval: int = 30,
        timeout: int = 600,
    ) -> None:
        """
        Waits for the backup file to be created in the specified path.

        Args:
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            path (str): The path where the backup file is expected.
            subcloud (Optional[str]): The name of the subcloud to check.
            check_interval (int): Time interval (in seconds) to check for file creation. Defaults to 30.
            timeout (int): Maximum time (in seconds) to wait for file creation. Defaults to 600.

        Returns:
            None:
        """

        def check_backup_created() -> str:
            """
            Checks if the backup has been created.

            Returns:
                str: A message indicating whether the backup has been successfully created or not.
            """
            check_file = FileKeywords(con_ssh).validate_file_exists_with_sudo(path)
            if check_file:
                return f"Backup should be created at {path}"
            else:
                return "Backup not created yet."

        validate_equals_with_retry(
            function_to_execute=check_backup_created,
            expected_value=f"Backup should be created at {path}",
            validation_description=f"Backup creation for subcloud {subcloud} completed.",
            timeout=timeout,
            polling_sleep_time=check_interval,
        )

    def reject_delete_subcloud_backup(
        self,
        con_ssh: SSHConnection,
        release: str,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        group: Optional[str] = None,
        sysadmin_password: Optional[str] = None,
    ) -> None:
        """
        Sends the command to delete the backup of the specified subcloud and expects a command rejection.

        Args:
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            release (str): Required to delete a release backup.
            subcloud (Optional[str]): The name of the subcloud to delete the backup. Defaults to None.
            local_only (bool): If True, only deletes the local backup in the subcloud. Defaults to False.
            group (Optional[str]): Subcloud group name to delete backup. Defaults to None.
            sysadmin_password (Optional[str]): Subcloud sysadmin password needed for deletion on local_path. Defaults to None.

        Returns:
            None:
        """
        # Command construction for backup deletion
        cmd = f"dcmanager subcloud-backup delete {release}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if local_only:
            cmd += " --local-only"
        if group:
            cmd += f" --group {group}"
        if sysadmin_password:
            cmd += f" --sysadmin-password {sysadmin_password}"

        self.ssh_connection.send(self._wrap_command(cmd))
        rejected = self.validate_cmd_rejection_return_code(self.ssh_connection)
        validate_equals(rejected, True, "Validate backup command was rejected.")

    def delete_subcloud_backup_expect_fail(
        self,
        release: str,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        group: Optional[str] = None,
        sysadmin_password: Optional[str] = None,
    ) -> str:
        """
        Sends the command to delete a subcloud backup, expecting the command itself to fail.

        The delete is synchronous: dcmanager runs the delete playbook while the request is open
        and the CLI returns an error when the playbook fails or times out. The failure is
        therefore reported through the return code instead of a status the caller has to wait for.

        Args:
            release (str): Required to delete a release backup.
            subcloud (Optional[str]): The name of the subcloud to delete the backup. Defaults to None.
            local_only (bool): If True, only deletes the local backup in the subcloud. Defaults to False.
            group (Optional[str]): Subcloud group name to delete backup. Defaults to None.
            sysadmin_password (Optional[str]): Subcloud sysadmin password needed for deletion on local_path. Defaults to None.

        Returns:
            str: The error output of the command, so the caller can validate the exact message.
        """
        cmd = f"dcmanager subcloud-backup delete {release}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if local_only:
            cmd += " --local-only"
        if group:
            cmd += f" --group {group}"
        if sysadmin_password:
            cmd += f" --sysadmin-password {sysadmin_password}"

        output = self.ssh_connection.send(self._wrap_command(cmd))
        failed = self.validate_cmd_rejection_return_code(self.ssh_connection)
        validate_equals(failed, True, "Validate the backup delete command failed.")
        if isinstance(output, list):
            return "\n".join(str(line).strip() for line in output)
        return str(output).strip()

    def delete_subcloud_backup(
        self,
        con_ssh: SSHConnection,
        release: str,
        path: Optional[str] = None,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        group: Optional[str] = None,
        sysadmin_password: Optional[str] = None,
        subcloud_list: Optional[list] = None,
    ) -> None:
        """
        Sends the command to delete the backup of the specified subcloud and waits for confirmation of its deletion.

        Args:
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            release (str): Required to delete a release backup.
            path (Optional[str]): The path where the backup file is located. Defaults to None.
            subcloud (Optional[str]): The name of the subcloud to delete the backup. Defaults to None.
            local_only (bool): If True, only deletes the local backup in the subcloud. Defaults to False.
            group (Optional[str]): Subcloud group name to delete backup. Defaults to None.
            sysadmin_password (Optional[str]): Subcloud sysadmin password needed for deletion on local_path. Defaults to None.
            subcloud_list (Optional[list]): List of subcloud names when deleting backups for a group. Defaults to None.

        Returns:
            None:
        """
        # Command construction for backup deletion
        cmd = f"dcmanager subcloud-backup delete {release}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if local_only:
            cmd += " --local-only"
        if group:
            cmd += f" --group {group}"
        if sysadmin_password:
            cmd += f" --sysadmin-password {sysadmin_password}"

        self.ssh_connection.send(self._wrap_command(cmd))
        self.validate_success_return_code(self.ssh_connection)

        if group:
            for subcloud_name in subcloud_list:
                ssh_connection = LabConnectionKeywords().get_subcloud_ssh(subcloud_name) if local_only else con_ssh
                backup_path = self.get_backup_path(subcloud_name, release, local_only)

                self.wait_for_backup_deletion(ssh_connection, backup_path, subcloud_name)
        else:
            self.wait_for_backup_deletion(con_ssh, path, subcloud)

    def wait_for_backup_deletion(self, con_ssh: SSHConnection, path: str, subcloud: str) -> None:
        """
        Waits for the backup to be deleted by checking for the absence of the backup file.

        Args:
            con_ssh (SSHConnection): SSH connection object to execute the command.
            path (str): The path where the backup file was located.
            subcloud (str): The name of the subcloud to delete the backup.

        Returns:
            None:
        """

        def check_backup_deleted() -> str:
            """
            Checks if the backup has been deleted.

            Returns:
                str: Confirmation message if the backup is deleted, otherwise an error message.
            """
            check_file = FileKeywords(con_ssh).validate_file_exists_with_sudo(path)
            if not check_file:
                return f"Backup successfully deleted from {path} for {subcloud}"
            else:
                return f"Backup still exists at {path}."

        # Using validate_equals_with_retry to ensure the backup is deleted.
        validate_equals_with_retry(function_to_execute=check_backup_deleted, expected_value=f"Backup successfully deleted from {path} for {subcloud}", validation_description=f"Backup deletion for subcloud {subcloud} completed.", timeout=60)

    def wait_for_backup_status_complete(
        self,
        subcloud: str,
        expected_status: str,
        check_interval: int = 30,
        timeout: int = 600,
    ) -> None:
        """
        Waits for subcloud backup status to be the expected status.

        Args:
            subcloud (str): The name of the subcloud to check.
            expected_status (str): Sets status to be verified.
            check_interval (int): Time interval (in seconds) to check for file creation. Defaults to 30.
            timeout (int): Maximum time (in seconds) to wait for file creation. Defaults to 600.

        Returns:
            None:
        """

        def check_backup_status_completed() -> bool:
            """
            Checks if the backup has been created.

            Returns:
                bool: Return if backup condition is met.
            """
            dcmanager_subcloud_obj = DcManagerSubcloudShowKeywords(self.ssh_connection).get_dcmanager_subcloud_show(subcloud).get_dcmanager_subcloud_show_object()
            backup_flag = dcmanager_subcloud_obj.get_backup_status()
            return backup_flag == expected_status

        validate_equals_with_retry(
            function_to_execute=check_backup_status_completed,
            expected_value=True,
            validation_description=f"Wait for backup creation of subcloud {subcloud} to be {expected_status}.",
            timeout=timeout,
            polling_sleep_time=check_interval,
        )

    def restore_subcloud_backup(
        self,
        sysadmin_password: str,
        con_ssh: SSHConnection,
        with_install: Optional[bool] = False,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        restore_values_path: Optional[str] = None,
        group: Optional[str] = None,
        registry: bool = False,
        factory: bool = False,
        auto_restore: bool = False,
        release: Optional[str] = None,
        subcloud_list: Optional[list] = None,
        timeout: int = 3600,
        wait: bool = True,
    ) -> None:
        """
        Sends the command to restore a subcloud backup.

        Args:
            sysadmin_password (str): Subcloud sysadmin password needed for backup creation.
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            with_install (Optional[bool]): If included, the subcloud will be reinstalled prior to being restored from backup data.
            subcloud (Optional[str]): The name of the subcloud to backup. Defaults to None.
            local_only (bool): If True, backup will be retrieved from file stored in the subcloud. Defaults to False.
            restore_values_path (Optional[str]): Reference to the restore playbook overrides yaml file,
             as listed in the product documentation for the ansible restore. Default as None
            group (Optional[str]): Subcloud group name to create backup. Defaults to None.
            registry (bool): Option to add the registry backup in the same task. Defaults to False.
            factory (bool): Restore from factory backup. Defaults to False.
            auto_restore (bool): Auto-restore mode. Defaults to False.
            release (Optional[str]): Release version required to check backup. Defaults to None.
            subcloud_list (Optional[list]): List of subcloud names when restoring a group backup. Defaults to None.
            timeout (int): Maximum time (in seconds) to wait for the restore to complete. Defaults to 3600.
            wait (bool): If True, wait for restore completion internally. Set False to trigger only and
                let the caller own the completion wait. Defaults to True.
        """
        # Command construction
        cmd = f"dcmanager subcloud-backup restore --sysadmin-password {sysadmin_password}"
        # factory only receives the subcloud parameter, invalidate any other
        if factory:
            get_logger().log_info("Factory install ony receives the subcloud as parameter, invalidating any other.")
            cmd += " --factory"
            local_only = False
            with_install = False
            registry = False
            release = False

        if with_install:
            self._ensure_install_values([subcloud] if subcloud else subcloud_list or [])

        if local_only:
            cmd += " --local-only"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if with_install:
            cmd += " --with-install"
        if restore_values_path:
            cmd += f" --restore-values {restore_values_path}"
        if group:
            cmd += f" --group {group}"
        if registry:
            cmd += " --registry-images"
        if release:
            cmd += f" --release {release}"
        if auto_restore:
            cmd += " --auto"

        self.ssh_connection.send(self._wrap_command(cmd))
        self.validate_success_return_code(self.ssh_connection)

        if not wait:
            return

        if group:
            for subcloud_name in subcloud_list:

                self.wait_for_backup_restore(con_ssh, subcloud_name, timeout=timeout)

        else:
            self.wait_for_backup_restore(con_ssh, subcloud, timeout=timeout)

    def wait_for_backup_restore(
        self,
        con_ssh: SSHConnection,
        subcloud: Optional[str],
        check_interval: int = 60,
        timeout: int = 3600,
    ) -> None:
        """
        Waits for the restore operation to be completed.

        Args:
            con_ssh (SSHConnection): SSH connection to execute the command (central_ssh or subcloud_ssh).
            subcloud (Optional[str]): The name of the subcloud to check.
            check_interval (int): Time interval (in seconds) to check for file creation. Defaults to 30.
            timeout (int): Maximum time (in seconds) to wait for file creation. Defaults to 600.

        Returns:
            None:
        """

        def check_restore_completed() -> str:
            """
            Checks if restore has been completed.

            Returns:
                str: A message indicating whether the backup has been successfully created or not.
            """
            deploy_status = DcManagerSubcloudShowKeywords(con_ssh).get_dcmanager_subcloud_show(subcloud).get_dcmanager_subcloud_show_object().get_deploy_status()

            if deploy_status == "complete":
                return f"{subcloud} backup restored."
            elif deploy_status == "restore-failed":
                return f"{subcloud} backup restore failed."
            elif deploy_status == "factory-restore-complete":
                return f"{subcloud} backup restored."
            else:
                return "Restore not done yet."

        validate_equals_with_retry(
            function_to_execute=check_restore_completed,
            expected_value=f"{subcloud} backup restored.",
            validation_description=f"Backup restore operation for {subcloud} completed.",
            timeout=timeout,
            polling_sleep_time=check_interval,
            failure_values=[f"{subcloud} backup restore failed."]
        )

    def restore_subcloud_backup_with_error(
        self,
        sysadmin_password: Optional[str] = None,
        subcloud: Optional[str] = None,
        local_only: bool = False,
        group: Optional[str] = None,
        registry: bool = False,
        factory: bool = False,
        auto_restore: bool = False,
        release: Optional[str] = None,
        with_install: bool = False,
    ) -> tuple:
        """Sends the restore command and returns output and rc without asserting.

        Used for negative testing where the command is expected to be rejected.

        Args:
            sysadmin_password (Optional[str]): Subcloud sysadmin password. Defaults to None for testing missing password.
            subcloud (Optional[str]): Name of the subcloud to restore. Defaults to None.
            local_only (bool): If True, restore from local backup. Defaults to False.
            group (Optional[str]): Subcloud group name. Defaults to None.
            registry (bool): Include registry images in restore. Defaults to False.
            factory (bool): Restore from factory backup. Defaults to False.
            auto_restore (bool): Auto-restore mode. Defaults to False.
            release (Optional[str]): Release version. Defaults to None.
            with_install (bool): Reinstall before restore. Defaults to False.

        Returns:
            tuple: (output_str, return_code_int).
        """
        if with_install and subcloud:
            self._ensure_install_values([subcloud])

        cmd = "dcmanager subcloud-backup restore"
        if sysadmin_password:
            cmd += f" --sysadmin-password {sysadmin_password}"
        if subcloud:
            cmd += f" --subcloud {subcloud}"
        if group:
            cmd += f" --group {group}"
        if local_only:
            cmd += " --local-only"
        if registry:
            cmd += " --registry-images"
        if factory:
            cmd += " --factory"
        if auto_restore:
            cmd += " --auto"
        if release:
            cmd += f" --release {release}"
        if with_install:
            cmd += " --with-install"
        output = self.ssh_connection.send(source_openrc(cmd))
        rc = self.ssh_connection.get_return_code()
        if isinstance(output, list):
            output = "\n".join(str(line).strip() for line in output)
        return output, rc

    def _ensure_install_values(self, subcloud_names: List[str]) -> None:
        """Register install values for subclouds that have none, before a restore with install.

        dcmanager rejects a restore with install for a subcloud without install values,
        before checking the other arguments.

        Args:
            subcloud_names (List[str]): Names of the subclouds to be restored.

        Raises:
            KeywordException: If a subcloud has no install values and its install values file or BMC password is not available.
        """
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        for subcloud_name in subcloud_names:
            if GetSubcloudKeywords().has_install_values(subcloud_name):
                continue
            install_file = None
            if deployment_assets_config.has_subcloud_deployment_assets(subcloud_name):
                install_file = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name).get_install_file()
            if not install_file:
                raise KeywordException(f"Subcloud '{subcloud_name}' has no install values and no install values file is configured for it in the deployment assets.")
            if not FileKeywords(self.ssh_connection).file_exists(install_file):
                raise KeywordException(f"Subcloud '{subcloud_name}' has no install values and its install values file was not found on the system controller: {install_file}")
            get_logger().log_info(f"Subcloud '{subcloud_name}' has no install values, registering them from {install_file}")
            subcloud_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
            if not subcloud_config:
                raise KeywordException(f"Subcloud '{subcloud_name}' is not in the lab config, cannot get its BMC password.")
            bmc_password = subcloud_config.get_bm_password()
            if not bmc_password:
                raise KeywordException(f"Subcloud '{subcloud_name}' has no bm_password in the lab config, cannot register install values.")
            DcManagerSubcloudUpdateKeywords(self.ssh_connection).dcmanager_subcloud_update_install_values(subcloud_name, install_file, bmc_password)

    def restore_subcloud_backup_prompt_check(self, subcloud: str) -> str:
        """Run restore without --sysadmin-password and capture the password prompt.

        Sends Ctrl+C after detecting the prompt to cancel the operation.
        Used to validate the CLI prompts for password when not provided.

        Args:
            subcloud (str): Name of the subcloud to restore.

        Returns:
            str: The output captured up to and including the password prompt.
        """
        password_prompt = PromptResponse("assword", "\x03")
        shell_prompt = PromptResponse("$", None)
        cmd = source_openrc(f"dcmanager subcloud-backup restore --subcloud {subcloud}")
        self.ssh_connection.send_expect_prompts(cmd, [password_prompt, shell_prompt])
        return password_prompt.get_complete_output()

    # -----------------------------------------------------------------
    # Orchestration helpers (create/restore workflows on top of the CLI)
    # -----------------------------------------------------------------

    def _get_subcloud_password(self, subcloud_name: str) -> str:
        """Return the sysadmin password for a subcloud from lab config.

        Args:
            subcloud_name (str): Subcloud name.

        Returns:
            str: The subcloud sysadmin password.
        """
        return ConfigurationManager.get_lab_config().get_subcloud(subcloud_name).get_admin_credentials().get_password()

    def _get_subcloud_sw_version(self, subcloud_name: str) -> str:
        """Return the software version reported by dcmanager for a subcloud.

        Args:
            subcloud_name (str): Subcloud name.

        Returns:
            str: The subcloud software version.
        """
        return DcManagerSubcloudShowKeywords(self.ssh_connection).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_software_version()

    def _remove_home_backup_archives(self, subcloud_name: str) -> None:
        """Remove leftover platform-backup archives from the subcloud home directory.

        Custom-path local backups are written under /home and are verification
        artifacts only (restore reads from /opt). Left in place they push /home past
        the backup size precheck and cause later backups to fail, so clear any such
        archive before creating a new backup.

        Args:
            subcloud_name (str): Subcloud whose home archives should be cleared.
        """
        lab_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        home_user = lab_config.get_admin_credentials().get_user_name()
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        home_dir = f"/home/{home_user}/"
        for file_name in FileKeywords(subcloud_ssh).get_files_in_dir(home_dir, is_sudo=True):
            if "platform_backup" in file_name and file_name.endswith(".tgz"):
                FileKeywords(subcloud_ssh).delete_file(f"{home_dir}{file_name}")

    def _create_backup_values_yaml(self, subcloud_name: str, content: str) -> str:
        """Create a backup-values yaml on the system controller.

        Args:
            subcloud_name (str): Subcloud name (used for the file name).
            content (str): YAML content.

        Returns:
            str: The created yaml file name.
        """
        backup_yaml = f"{subcloud_name}_backup_values.yaml"
        FileKeywords(self.ssh_connection).create_file_with_echo(backup_yaml, content)
        return backup_yaml

    def _is_duplex_subcloud(self, subcloud_name: str) -> bool:
        """Return True if the subcloud is configured as a duplex lab.

        Args:
            subcloud_name (str): Subcloud name.

        Returns:
            bool: True if the subcloud lab type is Duplex.
        """
        return ConfigurationManager.get_lab_config().get_subcloud(subcloud_name).get_lab_type() == LabTypeEnum.DUPLEX.value

    def _power_off_if_duplex_install(self, subcloud_name: str, with_install: bool) -> None:
        """Power off all controllers of a duplex subcloud before an install-based restore.

        A duplex restore with install reinstalls the subcloud from scratch, which
        requires the controllers to be powered off first (mirrors DX deployment).
        No-op for simplex subclouds or when the restore does not reinstall.

        Args:
            subcloud_name (str): Subcloud to power off if it is duplex.
            with_install (bool): Whether the restore reinstalls the subcloud.
        """
        if with_install and self._is_duplex_subcloud(subcloud_name):
            get_logger().log_info(f"Powering off duplex subcloud '{subcloud_name}' controllers before install-based restore")
            PowerKeywords(self.ssh_connection).power_off_subcloud(subcloud_name)

    def _unmanage_subcloud_for_restore(self, subcloud_name: str) -> None:
        """Unmanage a subcloud before a restore if it is currently managed.

        The 'dcmanager subcloud-backup restore' operation requires the subcloud to
        be unmanaged and in a valid deploy state. Subclouds selected for restore are
        online and managed, so unmanage them first. Idempotent - a no-op if the
        subcloud is already unmanaged.

        Args:
            subcloud_name (str): Subcloud to unmanage before restore.
        """
        management_state = DcManagerSubcloudListKeywords(self.ssh_connection).get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_management()
        if management_state == "managed":
            get_logger().log_info(f"Unmanaging subcloud '{subcloud_name}' before restore")
            DcManagerSubcloudManagerKeywords(self.ssh_connection).get_dcmanager_subcloud_unmanage(subcloud_name, timeout=60)
        else:
            get_logger().log_info(f"Subcloud '{subcloud_name}' is already '{management_state}', skipping unmanage before restore")

    def _resolve_backup_release(self, release: str) -> str:
        """Resolve a backup release token into a concrete software version string.

        Accepts the same convention as the subcloud picker: the literals ``"N"``,
        ``"N-1"`` and ``"N-2"`` are resolved against the central cloud version
        manager; any other value is treated as an explicit version and returned
        unchanged.

        Args:
            release (str): Release token ("N", "N-1", "N-2") or an explicit version.

        Returns:
            str: Concrete software version string.
        """
        return CloudPlatformVersionManagerClass().resolve_release_token(release)

    def _record_backup_kpi(self, subcloud_name: str, subcloud_version: str, variant: str, kpi_group: str, name_prefix: str, duration_seconds: float) -> None:
        """Record a subcloud backup's wall-clock duration as a KPI (best-effort).

        Backup duration is measured by the test's own clock (the span from the
        backup create request to the completed backup_status), not mined from log
        markers, because the backup is a single bounded operation with no per-phase
        breakdown worth separate KPIs. A record failure is logged and never fails
        the backup.

        Args:
            subcloud_name (str): Subcloud that was backed up.
            subcloud_version (str): Subcloud software version (KPI tag).
            variant (str): Backup variant tag ("central" or "local").
            kpi_group (str): KPI catalog group.
            name_prefix (str): KPI name prefix.
            duration_seconds (float): Measured backup duration in seconds.
        """
        try:
            system_controller_version = CloudPlatformVersionManager.get_sw_version().get_name()
            DcKpiRecorderKeywords().record_wall_clock_duration(
                duration_seconds,
                kpi_category="Backup_Restore",
                kpi_group=kpi_group,
                name_prefix=name_prefix,
                subcloud_version=subcloud_version,
                system_controller_version=system_controller_version,
                extra_details={"variant": variant},
            )
        except Exception as kpi_error:
            get_logger().log_info(f"Backup KPI recording skipped for {subcloud_name}: {kpi_error}")

    def create_central_backup(self, subcloud_name: str, backup_values: bool = False) -> None:
        """Create a subcloud backup on central storage and wait for completion.

        Args:
            subcloud_name (str): Subcloud to back up.
            backup_values (bool): If True, pass a backup-values yaml with exclude_dirs. Defaults to False.
        """
        password = self._get_subcloud_password(subcloud_name)
        sw_version = self._get_subcloud_sw_version(subcloud_name)
        self._remove_home_backup_archives(subcloud_name)

        backup_yaml = None
        if backup_values:
            backup_yaml = self._create_backup_values_yaml(subcloud_name, 'exclude_dirs: "/opt/patching/**/*"')

        central_path = f"{CENTRAL_BACKUP_PATH}{subcloud_name}/{sw_version}"
        get_logger().log_info(f"Create central backup for subcloud '{subcloud_name}'")
        start_time = time.monotonic()
        self.create_subcloud_backup(password, self.ssh_connection, path=central_path, subcloud=subcloud_name, release=sw_version, backup_yaml=backup_yaml, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="backup_status", in_progress_states=BACKUP_IN_PROGRESS_STATES, complete_state=COMPLETE_CENTRAL_STATUS)
        self._record_backup_kpi(subcloud_name, sw_version, "central", "dcmanager_central_backup", "dcmanager-central-backup", time.monotonic() - start_time)

    def create_local_backup(self, subcloud_name: str, custom_path: bool = False, backup_values: bool = False, registry: bool = False) -> None:
        """Create a subcloud backup on local storage and wait for completion.

        Args:
            subcloud_name (str): Subcloud to back up.
            custom_path (bool): If True, redirect the backup to the home directory. Defaults to False.
            backup_values (bool): If True, pass a backup-values yaml with exclude_dirs. Defaults to False.
            registry (bool): If True, include the subcloud local registry images in the backup. Defaults to False.
        """
        lab_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        password = lab_config.get_admin_credentials().get_password()
        sw_version = self._get_subcloud_sw_version(subcloud_name)
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        self._remove_home_backup_archives(subcloud_name)

        backup_yaml = None
        if backup_values:
            backup_yaml = self._create_backup_values_yaml(subcloud_name, 'exclude_dirs: "/opt/patching/**/*"')

        get_logger().log_info(f"Create local backup for subcloud '{subcloud_name}'")
        start_time = time.monotonic()

        if custom_path:
            home_user = lab_config.get_admin_credentials().get_user_name()
            home_path = f"/home/{home_user}/"
            backup_yaml = self._create_backup_values_yaml(subcloud_name, f"backup_dir: {home_path}")
            self.create_subcloud_backup(password, subcloud_ssh, path=f"{home_path}{subcloud_name}_platform_backup_*.tgz", subcloud=subcloud_name, local_only=True, backup_yaml=backup_yaml, registry=registry, wait=False)
        else:
            backup_path = f"{LOCAL_BACKUP_PATH}{sw_version}/"
            self.create_subcloud_backup(password, subcloud_ssh, path=f"{backup_path}{subcloud_name}_platform_backup_*.tgz", subcloud=subcloud_name, local_only=True, release=sw_version, backup_yaml=backup_yaml, registry=registry, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="backup_status", in_progress_states=BACKUP_IN_PROGRESS_STATES, complete_state=COMPLETE_LOCAL_STATUS)
        self._record_backup_kpi(subcloud_name, sw_version, "local", "dcmanager_local_backup", "dcmanager-local-backup", time.monotonic() - start_time)

    def create_group_central_backup(self, group_name: str, subcloud_names: List[str]) -> None:
        """Create a central backup for a subcloud group and wait for all to complete.

        Args:
            group_name (str): Name of the group to back up.
            subcloud_names (List[str]): Subclouds in the group.
        """
        password = self._get_subcloud_password(subcloud_names[0])
        release = self._get_subcloud_sw_version(subcloud_names[0])
        get_logger().log_info(f"Create central backup for subcloud group '{group_name}'")
        self.create_subcloud_backup(password, self.ssh_connection, group=group_name, subcloud_list=subcloud_names, release=release, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_subclouds(subcloud_names=subcloud_names, field_to_watch="backup_status", in_progress_states=BACKUP_IN_PROGRESS_STATES, complete_state=COMPLETE_CENTRAL_STATUS)

    def create_group_local_backup(self, group_name: str, subcloud_names: List[str]) -> None:
        """Create a local backup for a subcloud group and wait for all to complete.

        Args:
            group_name (str): Name of the group to back up.
            subcloud_names (List[str]): Subclouds in the group.
        """
        password = self._get_subcloud_password(subcloud_names[0])
        release = self._get_subcloud_sw_version(subcloud_names[0])
        get_logger().log_info(f"Create local backup for subcloud group '{group_name}'")
        self.create_subcloud_backup(password, self.ssh_connection, group=group_name, subcloud_list=subcloud_names, local_only=True, release=release, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_subclouds(subcloud_names=subcloud_names, field_to_watch="backup_status", in_progress_states=BACKUP_IN_PROGRESS_STATES, complete_state=COMPLETE_LOCAL_STATUS)

    def _complete_duplex_restore(self, subcloud_name: str, with_install: bool) -> None:
        """Finish a duplex subcloud restore: reinstall controller-1, unlock it, run restore-complete.

        An install-based restore only reinstalls and restores controller-0. controller-1 stays
        powered off until it is PXE-reinstalled, so the subcloud is not healthy until then.
        No-op for simplex subclouds or when the restore does not reinstall.

        Args:
            subcloud_name (str): Restored subcloud.
            with_install (bool): Whether the restore reinstalled the subcloud.
        """
        if not (with_install and self._is_duplex_subcloud(subcloud_name)):
            return

        standby_host = DUPLEX_RESTORE_STANDBY_CONTROLLER
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        power_keywords = PowerKeywords(subcloud_ssh)

        get_logger().log_info(f"Reinstalling {standby_host} of subcloud '{subcloud_name}' via PXE")
        power_keywords.set_subcloud_boot_device_pxe(subcloud_name, standby_host)
        power_keywords.power_on_subcloud_host(subcloud_name, standby_host)
        validate_equals(SystemHostReinstallKeywords(subcloud_ssh).wait_for_host_reinstall(standby_host, STANDBY_REINSTALL_TIMEOUT), True, f"{standby_host} of subcloud '{subcloud_name}' reinstalled")

        get_logger().log_info(f"Unlocking {standby_host} of subcloud '{subcloud_name}'")
        validate_equals(SystemHostLockKeywords(subcloud_ssh).unlock_host(standby_host, exclude_alarm_ids=RESTORE_UNLOCK_EXCLUDED_ALARMS), True, f"{standby_host} of subcloud '{subcloud_name}' unlocked")

        get_logger().log_info(f"Running system restore-complete on subcloud '{subcloud_name}'")
        validate_equals(SystemRestoreCompleteKeywords(subcloud_ssh).system_restore_complete(), True, f"restore-complete on subcloud '{subcloud_name}' cleared the restore alarm")

    def restore_central_backup(self, subcloud_name: str, release: str, override_values: Optional[str] = None, with_install: bool = True) -> None:
        """Restore a subcloud from its central backup of the given release.

        The release identifies which backup to restore; it is independent of the
        subcloud's current running release. Powers off a duplex subcloud's
        controllers before an install-based restore.

        Args:
            subcloud_name (str): Subcloud to restore.
            release (str): Release of the backup to restore (e.g. the N-1 or N-2 backup).
            override_values (Optional[str]): Path to a restore-values yaml. Defaults to None.
            with_install (bool): If True, reinstall before restoring. Defaults to True.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_name)
        self._unmanage_subcloud_for_restore(subcloud_name)
        self._power_off_if_duplex_install(subcloud_name, with_install)
        get_logger().log_info(f"Restore central backup (release {release}) for subcloud '{subcloud_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, subcloud=subcloud_name, with_install=with_install, release=release, restore_values_path=override_values, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)
        self._complete_duplex_restore(subcloud_name, with_install)

    def restore_local_backup(self, subcloud_name: str, release: str, override_values: Optional[str] = None, with_install: bool = True, registry: bool = False) -> None:
        """Restore a subcloud from its local backup of the given release.

        The release identifies which backup to restore; it is independent of the
        subcloud's current running release. Powers off a duplex subcloud's
        controllers before an install-based restore.

        Args:
            subcloud_name (str): Subcloud to restore.
            release (str): Release of the backup to restore (e.g. the N-1 or N-2 backup).
            override_values (Optional[str]): Path to a restore-values yaml. Defaults to None.
            with_install (bool): If True, reinstall before restoring. Defaults to True.
            registry (bool): If True, also restore the subcloud local registry images. The
                backup must have been created with registry images. Defaults to False.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_name)
        self._unmanage_subcloud_for_restore(subcloud_name)
        self._power_off_if_duplex_install(subcloud_name, with_install)
        get_logger().log_info(f"Restore local backup (release {release}) for subcloud '{subcloud_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, subcloud=subcloud_name, local_only=True, with_install=with_install, release=release, restore_values_path=override_values, registry=registry, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)
        self._complete_duplex_restore(subcloud_name, with_install)

    def auto_restore_central_backup(self, subcloud_name: str, release: str) -> None:
        """Auto-restore a subcloud from its central backup of the given release.

        Args:
            subcloud_name (str): Subcloud to restore.
            release (str): Release of the backup to restore.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_name)
        self._unmanage_subcloud_for_restore(subcloud_name)
        self._power_off_if_duplex_install(subcloud_name, with_install=True)
        get_logger().log_info(f"Auto-restore central backup (release {release}) for subcloud '{subcloud_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, subcloud=subcloud_name, with_install=True, release=release, auto_restore=True, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)

    def auto_restore_local_backup(self, subcloud_name: str, release: str) -> None:
        """Auto-restore a subcloud from its local backup of the given release.

        Args:
            subcloud_name (str): Subcloud to restore.
            release (str): Release of the backup to restore.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_name)
        self._unmanage_subcloud_for_restore(subcloud_name)
        self._power_off_if_duplex_install(subcloud_name, with_install=True)
        get_logger().log_info(f"Auto-restore local backup (release {release}) for subcloud '{subcloud_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, subcloud=subcloud_name, local_only=True, with_install=True, release=release, auto_restore=True, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_single_subcloud(subcloud_name=subcloud_name, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)

    def factory_restore_backup(self, subcloud_name: str) -> None:
        """Factory-restore a subcloud from its factory backup.

        Triggers the factory restore and waits for the subcloud's deploy_status to
        reach a terminal state (one of FACTORY_RESTORE_TERMINAL_STATES), rather than
        the shared restore wait, which does not recognise 'install-failed' and would
        poll until timeout when the BMC has no SEL support. Reaching a terminal state
        means the restore attempt finished; whether it actually succeeded is decided
        by the caller validating the subcloud directly (factory-ready check), since
        'install-failed' can be a false negative on a no-SEL system.

        Args:
            subcloud_name (str): Subcloud to restore.
        """
        password = self._get_subcloud_password(subcloud_name)
        self._unmanage_subcloud_for_restore(subcloud_name)
        get_logger().log_info(f"Factory-restore backup for subcloud '{subcloud_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, subcloud=subcloud_name, factory=True, wait=False)
        self._wait_for_factory_restore_terminal_state(subcloud_name)

    def _wait_for_factory_restore_terminal_state(self, subcloud_name: str, check_interval: int = 60, timeout: int = 7200) -> None:
        """Wait until a factory restore's deploy_status reaches a terminal state.

        Returns as soon as deploy_status is one of FACTORY_RESTORE_TERMINAL_STATES.
        This deliberately does not fail on 'install-failed' or 'restore-failed': the
        caller validates actual success against the subcloud itself, because a
        successful factory restore can report 'install-failed' on a no-SEL system.

        Args:
            subcloud_name (str): Subcloud whose factory restore is being waited on.
            check_interval (int): Seconds between polls. Defaults to 60.
            timeout (int): Maximum seconds to wait for a terminal state. Defaults to 7200.
        """

        def get_deploy_status() -> str:
            """Return the subcloud's current deploy_status.

            Returns:
                str: The deploy_status reported by dcmanager.
            """
            return DcManagerSubcloudShowKeywords(self.ssh_connection).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_deploy_status()

        validate_equals_with_retry(
            function_to_execute=lambda: get_deploy_status() in FACTORY_RESTORE_TERMINAL_STATES,
            expected_value=True,
            validation_description=f"Subcloud {subcloud_name} factory restore reached a terminal deploy_status {FACTORY_RESTORE_TERMINAL_STATES}.",
            timeout=timeout,
            polling_sleep_time=check_interval,
        )

    def restore_group_central_backup(self, group_name: str, subcloud_names: List[str], release: str, with_install: bool = True) -> None:
        """Restore a subcloud group from central backups of the given release.

        The release identifies which backup to restore; it is independent of the
        subclouds' current running release. Powers off any duplex members before
        an install-based restore.

        Args:
            group_name (str): Group to restore.
            subcloud_names (List[str]): Subclouds in the group.
            release (str): Release of the backups to restore.
            with_install (bool): If True, reinstall before restoring. Defaults to True.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_names[0])
        for subcloud_name in subcloud_names:
            self._unmanage_subcloud_for_restore(subcloud_name)
            self._power_off_if_duplex_install(subcloud_name, with_install)
        get_logger().log_info(f"Restore central backup (release {release}) for subcloud group '{group_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, group=group_name, subcloud_list=subcloud_names, release=release, with_install=with_install, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_subclouds(subcloud_names=subcloud_names, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)
        for subcloud_name in subcloud_names:
            self._complete_duplex_restore(subcloud_name, with_install)

    def restore_group_local_backup(self, group_name: str, subcloud_names: List[str], release: str, with_install: bool = True) -> None:
        """Restore a subcloud group from local backups of the given release.

        The release identifies which backup to restore; it is independent of the
        subclouds' current running release. Powers off any duplex members before
        an install-based restore.

        Args:
            group_name (str): Group to restore.
            subcloud_names (List[str]): Subclouds in the group.
            release (str): Release of the backups to restore.
            with_install (bool): If True, reinstall before restoring. Defaults to True.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_names[0])
        for subcloud_name in subcloud_names:
            self._unmanage_subcloud_for_restore(subcloud_name)
            self._power_off_if_duplex_install(subcloud_name, with_install)
        get_logger().log_info(f"Restore local backup (release {release}) for subcloud group '{group_name}'")
        self.restore_subcloud_backup(password, self.ssh_connection, group=group_name, subcloud_list=subcloud_names, local_only=True, release=release, with_install=with_install, wait=False)

        DcManagerSubcloudStateWatcherKeywords(self.ssh_connection).watch_subclouds(subcloud_names=subcloud_names, field_to_watch="deploy_status", in_progress_states=RESTORE_IN_PROGRESS_STATES, complete_state=RESTORE_COMPLETE_STATUS)
        for subcloud_name in subcloud_names:
            self._complete_duplex_restore(subcloud_name, with_install)

    def delete_central_backup(self, subcloud_name: str, release: str) -> None:
        """Delete a subcloud's central backup for the given release and wait for removal.

        The central backup lives on the central cloud under
        ``/opt/dc-vault/backups/<subcloud>/<release>/``. The delete does not create
        anything - the backup must already exist.

        Args:
            subcloud_name (str): Subcloud whose central backup is deleted.
            release (str): Release of the backup to delete.
        """
        release = self._resolve_backup_release(release)
        central_path = f"{CENTRAL_BACKUP_PATH}{subcloud_name}/{release}"
        get_logger().log_info(f"Delete central backup (release {release}) for subcloud '{subcloud_name}'")
        self.delete_subcloud_backup(self.ssh_connection, release, path=central_path, subcloud=subcloud_name)

    def delete_local_backup(self, subcloud_name: str, release: str) -> None:
        """Delete a subcloud's local backup for the given release and wait for removal.

        The local backup lives on the subcloud under
        ``/opt/platform-backup/backups/<release>/``. The delete does not create
        anything - the backup must already exist.

        Args:
            subcloud_name (str): Subcloud whose local backup is deleted.
            release (str): Release of the backup to delete.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_name)
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        local_path = f"{LOCAL_BACKUP_PATH}{release}/"
        get_logger().log_info(f"Delete local backup (release {release}) for subcloud '{subcloud_name}'")
        self.delete_subcloud_backup(subcloud_ssh, release, path=local_path, subcloud=subcloud_name, local_only=True, sysadmin_password=password)

    def delete_group_central_backup(self, group_name: str, subcloud_names: List[str], release: str) -> None:
        """Delete a subcloud group's central backups for the given release and wait for removal.

        Args:
            group_name (str): Group whose central backups are deleted.
            subcloud_names (List[str]): Group member subclouds (used to wait for removal).
            release (str): Release of the backups to delete.
        """
        release = self._resolve_backup_release(release)
        get_logger().log_info(f"Delete central backup (release {release}) for subcloud group '{group_name}'")
        self.delete_subcloud_backup(self.ssh_connection, release, group=group_name, subcloud_list=subcloud_names)

    def delete_group_local_backup(self, group_name: str, subcloud_names: List[str], release: str) -> None:
        """Delete a subcloud group's local backups for the given release and wait for removal.

        Args:
            group_name (str): Group whose local backups are deleted.
            subcloud_names (List[str]): Group member subclouds (used to wait for removal).
            release (str): Release of the backups to delete.
        """
        release = self._resolve_backup_release(release)
        password = self._get_subcloud_password(subcloud_names[0])
        get_logger().log_info(f"Delete local backup (release {release}) for subcloud group '{group_name}'")
        self.delete_subcloud_backup(self.ssh_connection, release, local_only=True, group=group_name, sysadmin_password=password, subcloud_list=subcloud_names)
