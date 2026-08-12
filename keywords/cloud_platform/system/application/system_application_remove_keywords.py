from typing import Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.application.object.system_application_output import SystemApplicationOutput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_abort_keywords import SystemApplicationAbortKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteInput, SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords

# Statuses in which remove and delete are rejected, so a cleanup must abort or wait first.
IN_PROGRESS_STATUSES = (
    SystemApplicationStatusEnum.UPLOADING.value,
    SystemApplicationStatusEnum.APPLYING.value,
    SystemApplicationStatusEnum.UPDATING.value,
    SystemApplicationStatusEnum.REMOVING.value,
    SystemApplicationStatusEnum.DELETING.value,
)
SETTLE_TIMEOUT_SECONDS = 600
SETTLE_CHECK_INTERVAL_SECONDS = 15


class SystemApplicationRemoveKeywords(BaseKeyword):
    """
    Class for System application remove keywords
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def system_application_remove(self, system_application_remove_input: SystemApplicationRemoveInput) -> SystemApplicationOutput:
        """
        Remove an application specified in the parameter 'system_application_remove_input'.

        Args:
            system_application_remove_input (SystemApplicationRemoveInput): defines the application name, timeout,
                check interval, and if the removing must be forced or not.

        Returns:
            SystemApplicationOutput: the output of the system application-remove command.
        """
        # Gets the app name.
        app_name = system_application_remove_input.get_app_name()

        # Gets the command 'system application-remove' with its parameters configured.
        cmd = self.get_command(system_application_remove_input)

        # Executes the command 'system application-remove'
        output = self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)
        system_application_output = SystemApplicationOutput(output)

        # Tracks the execution of the command 'system application-remove' until its completion or a timeout.
        system_application_list_keywords = SystemApplicationListKeywords(self.ssh_connection)
        timeout = system_application_remove_input.get_timeout_in_seconds()
        check_interval = system_application_remove_input.get_check_interval_in_seconds()
        system_application_list_keywords.validate_app_status(app_name, "uploaded", timeout, check_interval)

        # If the execution arrived here the status of the application is 'uploaded', that is, the application was removed.
        system_application_output.get_system_application_object().set_status("uploaded")

        return system_application_output

    def get_command(self, system_application_remove_input: SystemApplicationRemoveInput) -> str:
        """
        Generates a string representing the 'system application-remove' command with parameters.

        Args:
            system_application_remove_input (SystemApplicationRemoveInput): an instance of SystemApplicationRemoveInput
                configured with the parameters needed to execute the 'system application-remove' command properly.

        Returns:
            str: a string representing the 'system application-remove' command, configured according to the parameters
                in the 'system_application_remove_input' argument.
        """
        force_as_param = ""
        if system_application_remove_input.get_force_removal():
            force_as_param = "-f"

        cmd = f"system application-remove {force_as_param} {system_application_remove_input.get_app_name()}"
        return cmd

    def system_application_remove_and_delete_app(self, app_name: str, force_removal: bool = False, force_deletion: bool = False, timeout_in_seconds: int = -1, check_interval_in_seconds: int = -1) -> str:
        """Remove and delete an application.

        Args:
            app_name (str): Name of the application to remove and delete.
            force_removal (bool): Whether to force the removal operation.
            force_deletion (bool): Whether to force the deletion operation.
            timeout_in_seconds (int): Timeout in seconds for the remove operation.
            check_interval_in_seconds (int): Check interval in seconds for the remove operation.

        Returns:
            str: the delete confirmation message.
        """
        remove_input = SystemApplicationRemoveInput()
        remove_input.set_app_name(app_name)
        remove_input.set_force_removal(force_removal)
        if timeout_in_seconds != -1:
            remove_input.set_timeout_in_seconds(timeout_in_seconds)
        if check_interval_in_seconds != -1:
            remove_input.set_check_interval_in_seconds(check_interval_in_seconds)
        self.system_application_remove(remove_input)

        delete_input = SystemApplicationDeleteInput()
        delete_input.set_app_name(app_name)
        delete_input.set_force_deletion(force_deletion)
        delete_message = SystemApplicationDeleteKeywords(self.ssh_connection).get_system_application_delete(delete_input)

        return delete_message

    def system_application_remove_with_error(self, app_name: str) -> str:
        """Remove application without force, allowing errors for negative testing.

        Runs 'system application-remove' without --force and returns the raw
        output without validating the return code. Used for negative tests
        that expect the command to be rejected.

        Args:
            app_name (str): Application name.

        Returns:
            str: Raw CLI output (may contain error/rejection message).
        """
        cmd = source_openrc(f"system application-remove {app_name}")
        output = self.ssh_connection.send(cmd)
        return "\n".join(output) if isinstance(output, list) else output

    def settle_app_status(self, app_name: str, timeout_in_seconds: int = SETTLE_TIMEOUT_SECONDS, check_interval_in_seconds: int = SETTLE_CHECK_INTERVAL_SECONDS) -> Optional[str]:
        """
        Wait until the application is in a status that remove or delete accepts.

        'applying' and 'updating' are aborted first, after a re-read of the status so a
        just-finished apply is not aborted; every other in-progress status ('uploading',
        'removing', 'deleting') is waited for.

        Args:
            app_name (str): Name of the application.
            timeout_in_seconds (int): Timeout in seconds for the wait.
            check_interval_in_seconds (int): Check interval in seconds for the wait.

        Returns:
            Optional[str]: The settled status, or None if the application is absent.
        """
        app_list_kw = SystemApplicationListKeywords(self.ssh_connection)
        status = self._get_app_status(app_name)
        if status not in IN_PROGRESS_STATUSES:
            return status

        abortable_statuses = (SystemApplicationStatusEnum.APPLYING.value, SystemApplicationStatusEnum.UPDATING.value)
        if status in abortable_statuses:
            # Re-read right before the abort: an apply that finished meanwhile must not be aborted,
            # because the abort is then rejected and fails the cleanup.
            status = self._get_app_status(app_name)
            if status in abortable_statuses:
                get_logger().log_info(f"{app_name} is '{status}', aborting it")
                SystemApplicationAbortKeywords(self.ssh_connection).system_application_abort(app_name)
            elif status not in IN_PROGRESS_STATUSES:
                return status

        if status == SystemApplicationStatusEnum.DELETING.value:
            validate_equals_with_retry(lambda: app_list_kw.is_app_present(app_name), False, f"{app_name} deletion completes", timeout=timeout_in_seconds, polling_sleep_time=check_interval_in_seconds)
            return None

        terminal_statuses = [state.value for state in SystemApplicationStatusEnum if state.value not in IN_PROGRESS_STATUSES]
        return app_list_kw.validate_app_status_in_list(app_name, terminal_statuses, timeout=timeout_in_seconds, polling_sleep_time=check_interval_in_seconds)

    def _get_app_status(self, app_name: str) -> Optional[str]:
        """
        Get the status of the application row.

        Args:
            app_name (str): Name of the application.

        Returns:
            Optional[str]: The status, or None if the application is absent.
        """
        application_list = SystemApplicationListKeywords(self.ssh_connection).get_system_application_list()
        if not application_list.is_in_application_list(app_name):
            return None
        return application_list.get_application(app_name).get_status()

    def cleanup_app_if_present(
        self,
        app_name: str,
        force_removal: bool = False,
        force_deletion: bool = False,
        timeout_in_seconds: int = -1,
        check_interval_in_seconds: int = -1,
        settle_in_progress: bool = False,
    ) -> None:
        """
        Remove and delete an application if it exists, handling applied, apply-failed and uploaded states.

        This is a common teardown operation that safely cleans up applications.
        An applied or apply-failed application is removed before it is deleted;
        any other status is deleted directly.

        With 'settle_in_progress' the cleanup also handles the states in which remove and
        delete are rejected: in-progress statuses are aborted or waited for first, and a
        'remove-failed' application is removed again before it is deleted.

        Args:
            app_name (str): Name of the application to clean up.
            force_removal (bool): Whether to force the removal operation.
            force_deletion (bool): Whether to force the deletion operation.
            timeout_in_seconds (int): Timeout in seconds for the remove operation (and the settle wait when enabled).
            check_interval_in_seconds (int): Check interval in seconds for the remove operation (and the settle wait when enabled).
            settle_in_progress (bool): Whether to settle in-progress statuses and re-remove a 'remove-failed' application first.
        """
        app_list_kw = SystemApplicationListKeywords(self.ssh_connection)

        if not app_list_kw.is_app_present(app_name):
            get_logger().log_info(f"App {app_name} not present, skipping cleanup")
            return

        if settle_in_progress:
            settle_timeout = timeout_in_seconds if timeout_in_seconds != -1 else SETTLE_TIMEOUT_SECONDS
            settle_interval = check_interval_in_seconds if check_interval_in_seconds != -1 else SETTLE_CHECK_INTERVAL_SECONDS
            settled_status = self.settle_app_status(app_name, settle_timeout, settle_interval)
            if settled_status is None:
                get_logger().log_info(f"App {app_name} no longer present after settling, skipping cleanup")
                return
            if settled_status == SystemApplicationStatusEnum.REMOVE_FAILED.value:
                get_logger().log_info(f"Removing {app_name} again (status: remove-failed)")
                remove_input = SystemApplicationRemoveInput()
                remove_input.set_app_name(app_name)
                remove_input.set_force_removal(force_removal)
                remove_input.set_timeout_in_seconds(settle_timeout)
                remove_input.set_check_interval_in_seconds(settle_interval)
                self.system_application_remove(remove_input)

        # Check if app is applied or apply-failed (needs remove) or just uploaded (needs delete only)
        apply_kw = SystemApplicationApplyKeywords(self.ssh_connection)

        if apply_kw.is_applied_or_failed(app_name):
            get_logger().log_info(f"Removing and deleting {app_name} (status: applied or apply-failed)")
            self.system_application_remove_and_delete_app(app_name, force_removal, force_deletion, timeout_in_seconds, check_interval_in_seconds)
        else:
            get_logger().log_info(f"Deleting {app_name} (status: uploaded)")
            delete_input = SystemApplicationDeleteInput()
            delete_input.set_app_name(app_name)
            delete_input.set_force_deletion(force_deletion)
            SystemApplicationDeleteKeywords(self.ssh_connection).get_system_application_delete(delete_input)

    def cleanup_app_if_failed(self, app_name: str, force_removal: bool = False, force_deletion: bool = False, timeout_in_seconds: int = -1, check_interval_in_seconds: int = -1) -> bool:
        """
        Remove and delete an application only when it is in a failed state.

        A failed application (upload-failed, apply-failed or remove-failed) must be cleaned up before
        it can be uploaded and applied again. An absent application, or one in any other state, is
        left untouched, so a healthy application can be reused as is.

        Args:
            app_name (str): Name of the application to clean up.
            force_removal (bool): Whether to force the removal operation.
            force_deletion (bool): Whether to force the deletion operation.
            timeout_in_seconds (int): Timeout in seconds for the remove operation.
            check_interval_in_seconds (int): Check interval in seconds for the remove operation.

        Returns:
            bool: True if the application was in a failed state and has been cleaned up, False if it
                was absent or not in a failed state.
        """
        if not SystemApplicationListKeywords(self.ssh_connection).is_app_in_failed_state(app_name):
            return False

        get_logger().log_info(f"{app_name} is in a failed state; cleaning it up")
        self.cleanup_app_if_present(app_name, force_removal, force_deletion, timeout_in_seconds, check_interval_in_seconds)
        return True
