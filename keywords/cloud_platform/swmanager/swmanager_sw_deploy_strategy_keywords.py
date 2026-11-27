import time

from framework.exceptions.keyword_exception import KeywordException
from framework.exceptions.validation_failure_error import ValidationFailureError
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.swmanager.objects.swmanager_sw_deploy_strategy_create_config import SwManagerSwDeployStrategyCreateConfig
from keywords.cloud_platform.swmanager.objects.swmanager_sw_deploy_strategy_show_output import SwManagerSwDeployStrategyShowOutput

STRATEGY_DELETE_TIMEOUT_SECONDS = 300
STRATEGY_DELETE_POLL_SECONDS = 15


class SwManagerSwDeployStrategyKeywords(BaseKeyword):
    """
    This class contains all the keywords related to the 'sw-manager sw-deploy-strategy' commands.
    """

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """Initializes SwManagerSwDeployStrategyKeywords.

        Args:
            ssh_connection (SSHConnection): The SSH connection object used for executing commands.
        """
        self.ssh_connection = ssh_connection

    def get_sw_deploy_strategy_abort(self) -> bool:
        """Aborts the sw-deploy-strategy.

        Returns:
            bool: True if abort was successful, False otherwise.
        """
        command = source_openrc("sw-manager sw-deploy-strategy abort")
        self.ssh_connection.send(command)
        try:
            self.validate_success_return_code(self.ssh_connection)
            return True
        except AssertionError:
            return False

    def get_sw_deploy_strategy_apply(self) -> bool:
        """Applies the sw-deploy-strategy.

        Returns:
            bool: True if apply command was successful, False otherwise.
        """
        command = source_openrc("sw-manager sw-deploy-strategy apply")
        self.ssh_connection.send(command)
        try:
            self.validate_success_return_code(self.ssh_connection)
            return True
        except AssertionError:
            return False

    def get_sw_deploy_strategy_create(self, config: SwManagerSwDeployStrategyCreateConfig) -> bool:
        """Creates the sw-deploy-strategy.

        Args:
            config (SwManagerSwDeployStrategyCreateConfig): Configuration object containing all create parameters.

        Returns:
            bool: True if create command was successful, False otherwise.
        """
        args_str = config.build_command_args()
        command = source_openrc(f"sw-manager sw-deploy-strategy create {args_str} {config.release}")
        self.ssh_connection.send(command)
        try:
            self.validate_success_return_code(self.ssh_connection)
            return True
        except AssertionError:
            return False

    def get_sw_deploy_strategy_show(self, timeout: int = 60) -> SwManagerSwDeployStrategyShowOutput:
        """Gets the sw-deploy-strategy show.

        Args:
            timeout (int): Timeout in seconds (default: 60).

        Returns:
            SwManagerSwDeployStrategyShowOutput: An object containing details of the prestage strategy.
        """
        command = source_openrc("sw-manager sw-deploy-strategy show")
        timeout_time = time.time() + timeout
        retry_interval = 10
        connection_retry_count = 0
        max_connection_retries = 3

        while time.time() < timeout_time:
            try:
                output = self.ssh_connection.send(command)
                return SwManagerSwDeployStrategyShowOutput(output)
            except Exception as e:
                error_msg = str(e).lower()
                if "connection" in error_msg or "timeout" in error_msg or "nonetype" in error_msg:
                    connection_retry_count += 1
                    if connection_retry_count <= max_connection_retries:
                        get_logger().log_info(f"Connection issue during system operation (attempt {connection_retry_count}/{max_connection_retries}), retrying in {retry_interval} seconds...")
                        time.sleep(retry_interval)
                        continue
                    else:
                        get_logger().log_warning("Max connection retries reached, continuing with longer interval...")
                        connection_retry_count = 0
                        time.sleep(30)
                else:
                    get_logger().log_debug(f"Non-connection error: {e}, retrying in {retry_interval} seconds...")
                    time.sleep(retry_interval)

        # Final attempt after timeout
        try:
            output = self.ssh_connection.send(command)
            return SwManagerSwDeployStrategyShowOutput(output)
        except Exception as e:
            get_logger().log_error(f"Final attempt failed: {e}")
            raise

    def get_current_state(self) -> str:
        """Get the current state of the sw-deploy-strategy.

        A zero-argument getter suitable for polling helpers (e.g.
        KubeUpgradeFaultInjectionKeywords.kill_process_until_state), which read the
        state on each iteration while disrupting a process.

        Returns:
            str: The strategy's current state (e.g. 'applying', 'aborting', 'aborted').
        """
        return self.get_sw_deploy_strategy_show().get_swmanager_sw_deploy_strategy_show().get_state()

    def get_sw_deploy_strategy_show_details(self) -> list:
        """Gets the sw-deploy-strategy show --details.

        Returns:
            list: Raw output of the sw-deploy-strategy show --details command.
        """
        command = source_openrc("sw-manager sw-deploy-strategy show --details")
        output = self.ssh_connection.send(command)
        return output

    def check_sw_deploy_strategy_exists(self) -> bool:
        """Checks if a sw-deploy-strategy exists without deleting it.

        Runs 'sw-manager sw-deploy-strategy show' once and checks for 'No strategy
        available' in its output. The output is not parsed, so a missing strategy is
        reported at once instead of after the show retries time out. A failed
        command fails the return code validation rather than being reported as no
        strategy.

        Returns:
            bool: True if a strategy exists, False if no strategy exists.
        """
        output = self.ssh_connection.send(source_openrc("sw-manager sw-deploy-strategy show"))
        self.validate_success_return_code(self.ssh_connection)
        return "No strategy available" not in "\n".join(output)

    def get_sw_deploy_strategy_delete(self) -> bool:
        """Starts sw-deploy-strategy deletion.

        Returns:
            bool: True if delete command was successful, False otherwise.
        """
        command = source_openrc("sw-manager sw-deploy-strategy delete")
        output = self.ssh_connection.send(command)
        try:
            self.validate_success_return_code(self.ssh_connection)
            self.log_delete_result(output)
            return True
        except AssertionError:
            return False

    def wait_for_state(self, state: list, timeout: int = 1800) -> bool:
        """Waits for the sw-deploy-strategy to reach a specific state.

        Args:
            state (list): The desired state to wait for.
            timeout (int): The maximum time to wait in seconds.

        Returns:
            bool: True if desired state is reached, False if timeout or terminal failure.
        """
        end_time = time.time() + timeout
        retry_interval = 15
        connection_issues = 0
        terminal_failure_states = ["abort-failed", "apply-failed", "build-failed"]

        while time.time() < end_time:
            try:
                output = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
                current_state = output.get_state()

                if current_state in state:
                    return True

                if current_state in terminal_failure_states:
                    get_logger().log_error(f"Strategy reached terminal failure state: {current_state}")
                    return False

                connection_issues = 0
            except Exception as e:
                connection_issues += 1
                error_msg = str(e).lower()
                if "connection" in error_msg or "timeout" in error_msg:
                    if connection_issues <= 5:
                        get_logger().log_info(f"Connection issue during state monitoring (#{connection_issues}), system may be rebooting. Retrying...")
                    else:
                        get_logger().log_warning("Extended connection issues detected, continuing to monitor...")
                else:
                    get_logger().log_debug(f"Error getting strategy status: {e}. Retrying...")

            if time.time() + retry_interval < end_time:
                time.sleep(retry_interval)

        return False

    def create_and_apply_sw_deploy_strategy(self, release: str, alarm_restrictions: str = None) -> None:
        """Creates a sw-deploy strategy for a release, applies it, waits for it to complete and deletes it.

        The strategy is created with --delete, which both patch apply and patch
        removal need. Validates each stage.

        Args:
            release (str): Release to deploy (e.g., 'starlingx-26.03.200').
            alarm_restrictions (str): Value for --alarm-restrictions ('strict', 'relaxed', 'permissive'). Not passed if None.

        Raises:
            ValidationFailureError: If creating, applying or completing the strategy fails.
        """
        if self.check_sw_deploy_strategy_exists():
            get_logger().log_warning(f"A sw-deploy strategy already exists (state: {self.get_current_state()}), deleting it before creating the strategy for {release}")
            self.delete_sw_deploy_strategy_and_wait()

        config = SwManagerSwDeployStrategyCreateConfig(release=release, delete=True, alarm_restrictions=alarm_restrictions)
        validate_equals(self.get_sw_deploy_strategy_create(config), True, f"Create sw-deploy strategy for {release}")
        # Validate the state itself rather than the wait's result, so a failure logs the state reached (e.g. 'build-failed').
        self.wait_for_state(["ready-to-apply", "build-failed"])
        validate_equals(self.get_current_state(), "ready-to-apply", f"sw-deploy strategy state for {release} after the build")
        validate_equals(self.get_sw_deploy_strategy_apply(), True, f"Apply sw-deploy strategy for {release}")
        self.wait_for_state(["applied", "apply-failed"])
        validate_equals(self.get_current_state(), "applied", f"sw-deploy strategy state for {release} after the apply")
        self.delete_sw_deploy_strategy_and_wait()

    def delete_sw_deploy_strategy_and_wait(self, timeout: int = STRATEGY_DELETE_TIMEOUT_SECONDS, polling_sleep_time: int = STRATEGY_DELETE_POLL_SECONDS) -> None:
        """Deletes the sw-deploy strategy and waits until it no longer exists.

        A strategy that is still applying cannot be deleted; the delete command then
        fails and so does this keyword.

        Args:
            timeout (int): Maximum time in seconds to wait for the strategy to be gone.
            polling_sleep_time (int): Seconds between checks.

        Raises:
            ValidationFailureError: If the delete command fails or the strategy still exists after the timeout.
        """
        validate_equals(self.get_sw_deploy_strategy_delete(), True, "Delete sw-deploy strategy")
        validate_equals_with_retry(self.check_sw_deploy_strategy_exists, False, "sw-deploy strategy is deleted", timeout=timeout, polling_sleep_time=polling_sleep_time)

    def wait_for_step(self, step_name: str, timeout: int = 1800) -> bool:
        """Waits for the sw-deploy-strategy to reach a given orchestration step or stage.

        Polls 'sw-deploy-strategy show' until the strategy is at ``step_name`` (matched
        against current-step and current-stage), or the timeout elapses. A terminal
        failure state ends the wait early.

        Args:
            step_name (str): The current-step or current-stage value to wait for.
            timeout (int): The maximum time to wait in seconds.

        Returns:
            bool: True if the step/stage is reached, False on timeout or terminal failure.
        """
        reached_status = "reached"
        waiting_status = "waiting"
        terminal_failure_states = ["abort-failed", "apply-failed", "build-failed"]

        def get_step_status() -> str:
            """Fetches the strategy once and reports its progress toward step_name.

            A transient connection/token error (expected while hosts reboot) is
            reported as ``waiting`` so polling continues; other errors propagate.

            Returns:
                str: ``reached`` if at step_name, the terminal failure state if
                failed, otherwise ``waiting``.
            """
            try:
                strategy = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
            except KeywordException as e:
                if "connection error or temporary issue" in str(e).lower():
                    get_logger().log_info(f"Transient connection issue while polling for step '{step_name}', treating as not-yet-reached and continuing to poll")
                    return waiting_status
                raise

            current_state = strategy.get_state()
            get_logger().log_info(f"Current stage: {strategy.get_current_stage()}, step: {strategy.get_current_step()} (state: {current_state}), waiting for: {step_name}")

            if strategy.is_at_step(step_name) or strategy.is_at_stage(step_name):
                return reached_status
            if current_state in terminal_failure_states:
                return current_state
            return waiting_status

        try:
            validate_equals_with_retry(
                get_step_status,
                reached_status,
                f"sw-deploy-strategy reaches step '{step_name}'",
                timeout=timeout,
                polling_sleep_time=5,
                failure_values=terminal_failure_states,
            )
            return True
        except ValidationFailureError:
            get_logger().log_error(f"Strategy reached a terminal failure state before step '{step_name}'")
            return False
        except TimeoutError:
            get_logger().log_error(f"Timed out after {timeout}s waiting for step '{step_name}'")
            return False

    def is_delete_completed(self, output: list) -> bool:
        """Checks if delete operation is completed based on output.

        Args:
            output (list): Command output to check.

        Returns:
            bool: True if deletion is completed or nothing to delete.
        """
        output_str = "".join(output)
        if "Nothing to delete" in output_str or "Strategy deleted" in output_str:
            get_logger().log_info("Strategy deletion completed or no strategy to delete")
            return True
        return False

    def log_delete_result(self, output: list) -> None:
        """Logs the result of delete operation.

        Args:
            output (list): Command output to analyze.
        """
        output_str = "".join(output)
        if "Nothing to delete" in output_str:
            get_logger().log_info("No strategy to delete")
        elif "Strategy deleted" in output_str:
            get_logger().log_info("Strategy deleted successfully")
        else:
            get_logger().log_warning(f"Unexpected deletion output: {output_str}")
