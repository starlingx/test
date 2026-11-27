from typing import List, Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than, validate_str_contains
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.dcmanager.dcmanager_conf_keywords import DcManagerConfKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_errors_keywords import DcManagerSubcloudErrorsKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_show_keywords import DcManagerSubcloudShowKeywords
from keywords.cloud_platform.dcmanager.objects.playbook_timeout_baseline_object import PlaybookTimeoutBaselineObject
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.pgrep.pgrep_keywords import PgrepKeywords

DCMANAGER_MANAGER_SERVICE_NAME = "dcmanager-manager"
DCMANAGER_ANSIBLE_LOG_DIR = "/var/log/dcmanager/ansible"
# Built-in dcmanager default for playbook_timeout, used when dcmanager.conf does not set it.
DCMANAGER_DEFAULT_PLAYBOOK_TIMEOUT_SECONDS = 3600
SERVICE_RESTART_TIMEOUT_SECONDS = 120
DCMANAGER_RESPONSIVE_TIMEOUT_SECONDS = 300
DCMANAGER_RESPONSIVE_POLLING_SECONDS = 5
PROCESS_EXIT_TIMEOUT_SECONDS = 30
PROCESS_EXIT_POLLING_SECONDS = 2


class DcManagerPlaybookTimeoutKeywords(BaseKeyword):
    """Keywords to induce and verify dcmanager playbook subprocess timeouts.

    dcmanager runs its subcloud operations as ansible-playbook subprocesses bounded by
    the 'playbook_timeout' option of dcmanager.conf. Lowering that option makes the
    timeout deterministic without touching any shipped playbook. These keywords apply
    and restore the option, snapshot the system controller before an operation, and
    verify afterwards that the playbook process tree was killed, the timeout was
    recorded against the subcloud, and dcmanager-manager stayed healthy.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active system controller.
        """
        self.ssh_connection = ssh_connection
        self.conf_keywords = DcManagerConfKeywords(ssh_connection)

    def get_configured_playbook_timeout(self) -> Optional[int]:
        """Get the playbook_timeout currently set in dcmanager.conf.

        Returns:
            Optional[int]: The configured value in seconds, or None when the option is not set.
        """
        return self.conf_keywords.get_playbook_timeout()

    def get_effective_playbook_timeout(self) -> int:
        """Get the playbook_timeout dcmanager is using, falling back to its built-in default.

        Returns:
            int: The effective playbook timeout, in seconds.
        """
        configured_timeout = self.conf_keywords.get_playbook_timeout()
        if configured_timeout is None:
            return DCMANAGER_DEFAULT_PLAYBOOK_TIMEOUT_SECONDS
        return configured_timeout

    def apply_induced_playbook_timeout(self, timeout_seconds: int) -> None:
        """Lower playbook_timeout and restart dcmanager-manager so the new value takes effect.

        Args:
            timeout_seconds (int): The playbook timeout to induce, in seconds.
        """
        self.conf_keywords.set_playbook_timeout(timeout_seconds)
        self._restart_dcmanager_manager()

    def restore_playbook_timeout(self, original_timeout_seconds: Optional[int]) -> None:
        """Put playbook_timeout back to its original value and restart dcmanager-manager.

        Args:
            original_timeout_seconds (Optional[int]): The value read before the timeout was induced. None removes the option.
        """
        self.conf_keywords.restore_playbook_timeout(original_timeout_seconds)
        self._restart_dcmanager_manager()

    def capture_baseline(self, subcloud_name: str) -> PlaybookTimeoutBaselineObject:
        """Snapshot the system controller right before triggering an operation.

        Take it after any dcmanager-manager restart, so that a later change in the
        process IDs can only come from the operation under test.

        Args:
            subcloud_name (str): Name of the subcloud the operation runs against.

        Returns:
            PlaybookTimeoutBaselineObject: The snapshot.
        """
        baseline = PlaybookTimeoutBaselineObject(subcloud_name)
        manager_pids = PgrepKeywords(self.ssh_connection).get_pids_by_command_line(DCMANAGER_MANAGER_SERVICE_NAME)
        validate_greater_than(len(manager_pids), 0, f"{DCMANAGER_MANAGER_SERVICE_NAME} is running before the operation")
        baseline.set_dcmanager_manager_pids(manager_pids)
        baseline.set_active_controller_name(SystemHostListKeywords(self.ssh_connection).get_active_controller().get_host_name())
        ansible_log_path = f"{DCMANAGER_ANSIBLE_LOG_DIR}/{subcloud_name}_playbook_output.log"
        baseline.set_ansible_log_path(ansible_log_path)
        baseline.set_ansible_log_line_count(FileKeywords(self.ssh_connection).get_file_line_count_with_sudo(ansible_log_path))
        get_logger().log_info(f"Captured baseline: {baseline}")
        return baseline

    def validate_playbook_processes_killed(self, recorded_pids: List[str]) -> None:
        """Validate that the playbook process and all its descendants are gone.

        An empty recording means the playbook was never seen running, which would make
        the check meaningless, so it is reported as a failure rather than a pass.

        Args:
            recorded_pids (List[str]): PIDs recorded while the playbook ran (see PgrepKeywords.get_recorded_pids).
        """
        validate_greater_than(len(recorded_pids), 0, "The playbook process was observed running before the timeout")
        pgrep_keywords = PgrepKeywords(self.ssh_connection)

        def get_still_running_pids() -> List[str]:
            """Get the recorded PIDs that are still alive.

            Returns:
                List[str]: PIDs that have not exited yet.
            """
            return pgrep_keywords.get_running_pids(recorded_pids)

        validate_equals_with_retry(
            function_to_execute=get_still_running_pids,
            expected_value=[],
            validation_description=f"None of the {len(recorded_pids)} recorded playbook PIDs is still running",
            timeout=PROCESS_EXIT_TIMEOUT_SECONDS,
            polling_sleep_time=PROCESS_EXIT_POLLING_SECONDS,
        )

    def validate_playbook_timeout_in_ansible_log(self, baseline: PlaybookTimeoutBaselineObject, expected_timeout_seconds: int) -> None:
        """Validate that dcmanager launched the playbook with the expected timeout.

        dcmanager writes 'Executing playbook command (timeout: <N>s)' to the subcloud
        ansible log when it starts a playbook. Only lines appended since the baseline
        are considered, so an earlier run cannot satisfy the check.

        The log can be rotated while the operation runs. The file then has fewer lines
        than at the baseline, and the lines written before the rotation are in the
        '.1' file, so both are searched.

        Args:
            baseline (PlaybookTimeoutBaselineObject): Snapshot taken before the operation.
            expected_timeout_seconds (int): The timeout the playbook is expected to have been started with.
        """
        expected_text = f"(timeout: {expected_timeout_seconds}s)"
        file_keywords = FileKeywords(self.ssh_connection)
        log_path = baseline.get_ansible_log_path()
        baseline_line_count = baseline.get_ansible_log_line_count()
        if file_keywords.get_file_line_count_with_sudo(log_path) < baseline_line_count:
            get_logger().log_info(f"{log_path} was rotated during the operation; searching {log_path}.1 too")
            new_lines = file_keywords.read_file_from_line_with_sudo(f"{log_path}.1", baseline_line_count, expected_text)
            new_lines += file_keywords.read_file_from_line_with_sudo(log_path, 0, expected_text)
        else:
            new_lines = file_keywords.read_file_from_line_with_sudo(log_path, baseline_line_count, expected_text)
        validate_greater_than(len(new_lines), 0, f"The ansible log of {baseline.get_subcloud_name()} shows a playbook started with {expected_text}")

    def validate_timeout_error_reported(self, subcloud_name: str, operation_stage: str) -> None:
        """Validate that 'dcmanager subcloud errors' lists the playbook timeout.

        When a playbook times out, dcmanager records 'Timeout occurred while <stage> subcloud <name>'.

        Args:
            subcloud_name (str): Name of the subcloud.
            operation_stage (str): The stage dcmanager reports in the message, for example 'backing-up' or 'rehoming'.
        """
        errors_output = DcManagerSubcloudErrorsKeywords(self.ssh_connection).get_dcmanager_subcloud_errors(subcloud_name)
        expected_message = f"Timeout occurred while {operation_stage} subcloud {subcloud_name}"
        validate_str_contains(errors_output.get_dcmanager_subcloud_errors_object().get_error_description(), expected_message, f"'dcmanager subcloud errors {subcloud_name}' lists the playbook timeout")

    def validate_no_error_reported(self, subcloud_name: str) -> None:
        """Validate that 'dcmanager subcloud errors' reports nothing for the subcloud.

        Args:
            subcloud_name (str): Name of the subcloud.
        """
        errors_output = DcManagerSubcloudErrorsKeywords(self.ssh_connection).get_dcmanager_subcloud_errors(subcloud_name)
        validate_equals(errors_output.has_errors(), False, f"'dcmanager subcloud errors {subcloud_name}' reports no errors")

    def validate_dcmanager_manager_healthy(self, baseline: PlaybookTimeoutBaselineObject) -> None:
        """Validate that dcmanager-manager survived the timeout without a restart or swact.

        Checks that the dcmanager-manager process IDs are the ones from the baseline,
        the active controller did not change, SM reports the service enabled-active,
        and dcmanager-manager still answers requests.

        Args:
            baseline (PlaybookTimeoutBaselineObject): Snapshot taken before the operation.
        """
        manager_pids = PgrepKeywords(self.ssh_connection).get_pids_by_command_line(DCMANAGER_MANAGER_SERVICE_NAME)
        validate_equals(sorted(manager_pids), baseline.get_dcmanager_manager_pids(), f"{DCMANAGER_MANAGER_SERVICE_NAME} was not restarted (process IDs unchanged)")
        active_controller_name = SystemHostListKeywords(self.ssh_connection).get_active_controller().get_host_name()
        validate_equals(active_controller_name, baseline.get_active_controller_name(), "No swact happened (active controller unchanged)")
        validate_equals(SMKeywords(self.ssh_connection).is_service_enabled(DCMANAGER_MANAGER_SERVICE_NAME), True, f"SM reports {DCMANAGER_MANAGER_SERVICE_NAME} enabled-active")
        validate_equals(self._is_dcmanager_manager_responsive(), True, "dcmanager-manager answers requests")

    def _restart_dcmanager_manager(self) -> None:
        """Restart dcmanager-manager through SM and wait until it is enabled and answering requests.

        Only dcmanager-manager is restarted: it is the only dcmanager service that reads
        'playbook_timeout' (subcloud_manager.py), so dcmanager-audit, dcmanager-orchestrator
        and the other services keep running untouched.
        """
        get_logger().log_info(f"Restarting {DCMANAGER_MANAGER_SERVICE_NAME} so the dcmanager.conf change takes effect")
        sm_keywords = SMKeywords(self.ssh_connection)
        sm_keywords.sm_restart(DCMANAGER_MANAGER_SERVICE_NAME)
        validate_equals(sm_keywords.wait_for_service_enabled(DCMANAGER_MANAGER_SERVICE_NAME, restart_timeout=SERVICE_RESTART_TIMEOUT_SECONDS), True, f"{DCMANAGER_MANAGER_SERVICE_NAME} is enabled-active after restart")
        validate_equals_with_retry(
            function_to_execute=self._is_dcmanager_manager_responsive,
            expected_value=True,
            validation_description="dcmanager-manager answers requests after the restart",
            timeout=DCMANAGER_RESPONSIVE_TIMEOUT_SECONDS,
            polling_sleep_time=DCMANAGER_RESPONSIVE_POLLING_SECONDS,
        )

    def _is_dcmanager_manager_responsive(self) -> bool:
        """Check whether dcmanager-manager itself answers a request.

        'dcmanager subcloud list' is served by dcmanager-api alone, so it cannot show that
        the manager is up. 'dcmanager subcloud update --group' goes through a synchronous RPC
        to dcmanager-manager; it is sent with the group the subcloud already belongs to, so it
        changes nothing. When the system controller has no subcloud yet (for example the
        destination of a rehome), only the API can be checked.

        Returns:
            bool: True if the manager answered the RPC, or if there is no subcloud to ask about and the API answers.
        """
        try:
            subcloud_list_output = DcManagerSubcloudListKeywords(self.ssh_connection).get_dcmanager_subcloud_list()
            subcloud_objects = subcloud_list_output.get_dcmanager_subcloud_list_objects()
            if not subcloud_objects:
                get_logger().log_info("No subcloud on this system controller: only dcmanager-api could be checked")
                return True
            subcloud_name = subcloud_objects[0].get_name()
            group_id = DcManagerSubcloudShowKeywords(self.ssh_connection).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_group_id()
            self.ssh_connection.send(source_openrc(f"dcmanager subcloud update {subcloud_name} --group {group_id}"))
            return self.ssh_connection.get_return_code() == 0
        except Exception as error:  # noqa: BLE001 - the manager is expected to be down while it restarts
            get_logger().log_info(f"dcmanager-manager did not answer yet: {error}")
            return False
