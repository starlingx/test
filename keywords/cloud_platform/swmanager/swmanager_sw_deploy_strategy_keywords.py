import time
from typing import List, Optional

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

    # Strategy states meaning the apply is over and the target stage can no longer
    # be reached. A transient non-"applying" reading (e.g. during a controller
    # swact/reboot or a dropped SSH connection) is NOT terminal and must not end
    # the wait, because storage/worker stages run only after the controller stages
    # have rebooted hosts.
    _TERMINAL_STATES = ["applied", "aborted", "abort-failed", "apply-failed", "build-failed"]

    # Terminal states that represent a FAILED (or aborted) outcome.
    # wait_for_state_fail_fast short-circuits to False as soon as one of these is
    # observed, UNLESS the caller explicitly asked to wait for that state (e.g. the
    # abort test waits for "aborted" as a success target). "applied" is deliberately
    # excluded: it is a success-only terminal state, never a failure.
    # See wait_for_state_fail_fast.
    _TERMINAL_FAILURE_STATES = ["aborted", "abort-failed", "apply-failed", "build-failed"]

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

    def get_sw_deploy_strategy_failure_summary(self) -> str:
        """Builds a concise, actionable one-line summary of the strategy's failure point.

        Reads 'sw-deploy-strategy show' and assembles a single line naming the
        observed state, apply-result, apply-reason (falling back to abort-result/
        abort-reason/build-reason when apply-reason is absent), and the stage/step/
        entity the strategy was on when it stopped - i.e. the failing host (e.g.
        controller-0) and why. It is intended for the fail-fast log line in
        wait_for_state so a terminal failure is immediately actionable instead of
        opaque. Best-effort: returns a short note if the strategy cannot be read.

        Returns:
            str: A one-line failure summary, e.g.
                "sw-deploy-strategy apply failed: state=aborted apply-result=failed apply-reason='host lock failed' at stage='sw-upgrade-controllers' step='lock-hosts' entity=['controller-0']".
        """
        try:
            strategy = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
        except Exception as e:
            return f"sw-deploy-strategy failure summary unavailable (could not read strategy show): {e}"

        state = strategy.get_state()
        apply_result = strategy.get_apply_result()
        # Prefer the apply reason, but fall back to the abort/build reason so the
        # summary carries a cause regardless of which phase terminally failed.
        reason = strategy.get_apply_reason() or strategy.get_abort_reason() or strategy.get_build_reason()
        stage = strategy.get_current_stage()
        step = strategy.get_current_step()
        entity_names = strategy.get_entity_names()

        return f"sw-deploy-strategy apply failed: state={state} apply-result={apply_result} apply-reason='{reason}' at stage='{stage}' step='{step}' entity={entity_names}"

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

    def wait_for_state_fail_fast(self, state: list, timeout: int = 1800) -> bool:
        """Waits for the sw-deploy-strategy to reach a state, failing fast on terminal failure.

        Behaves like ``wait_for_state`` but, in addition to the states handled
        there, also returns False as soon as the strategy reaches a terminal
        FAILURE state that the caller did NOT ask to wait for, logging a single
        actionable line (state, apply-result, apply-reason, failing stage/step/
        entity) so the caller's assertion fails right away with the failing host
        and reason instead of polling for the full timeout.

        A terminal state the caller explicitly requested is treated as success
        (returns True), never an early failure: e.g. a flow that waits for
        ["aborted", "applied"] still succeeds on "aborted". "applied" is always a
        success-only state and never triggers an early failure.

        This is a separate keyword (rather than a change to ``wait_for_state``) so
        existing callers of ``wait_for_state`` keep their exact prior behavior.

        Args:
            state (list): The desired state(s) to wait for.
            timeout (int): The maximum time to wait in seconds.

        Returns:
            bool: True if a desired state is reached, False on timeout or an
                unrequested terminal failure state.
        """
        end_time = time.time() + timeout
        retry_interval = 15
        connection_issues = 0
        # Terminal failure states that end the wait early, excluding any the caller
        # is explicitly waiting for (so a requested terminal state stays a success).
        early_failure_states = [s for s in self._TERMINAL_FAILURE_STATES if s not in state]

        while time.time() < end_time:
            try:
                output = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
                current_state = output.get_state()

                if current_state in state:
                    return True

                if current_state in early_failure_states:
                    get_logger().log_error(self.get_sw_deploy_strategy_failure_summary())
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

    def wait_for_stage(self, stage_keyword: str, timeout: int = 7200, retry_interval: int = 5) -> bool:
        """Waits for the applying strategy to reach a stage/step matching a keyword.

        Polls 'sw-deploy-strategy show' and returns True once the current stage or
        current step contains the given keyword (case-insensitive substring match),
        for example "sw-upgrade-storage-hosts" or "sw-upgrade-worker-hosts". Returns
        False on timeout or if the strategy reaches a terminal state before the
        stage is reached. Connection errors during host reboots are tolerated and
        polling continues.

        Args:
            stage_keyword (str): Substring to match in current stage/step (e.g. "sw-upgrade-worker-hosts").
            timeout (int): The maximum time to wait in seconds.
            retry_interval (int): The time between polling attempts in seconds.

        Example:
            wait_for_stage("sw-upgrade-worker-hosts", timeout=3600)

        Returns:
            bool: True if a stage/step matching the keyword is reached, False otherwise.
        """
        end_time = time.time() + timeout
        get_logger().log_info(f"Waiting up to {timeout}s for strategy stage matching '{stage_keyword}'...")
        keyword_lower = stage_keyword.lower()

        while time.time() < end_time:
            try:
                output = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
                current_state = output.get_state()
                current_stage = output.get_current_stage() or ""
                current_step = output.get_current_step() or ""

                if keyword_lower in current_stage.lower() or keyword_lower in current_step.lower():
                    get_logger().log_info(f"Strategy reached stage matching '{stage_keyword}': stage='{current_stage}', step='{current_step}'")
                    return True

                # Only stop if the apply reached a terminal state without ever hitting the stage.
                if current_state in self._TERMINAL_STATES:
                    get_logger().log_warning(f"Strategy reached terminal state '{current_state}' before reaching stage matching '{stage_keyword}'")
                    return False

                get_logger().log_info(f"Waiting for stage '{stage_keyword}': state='{current_state}', stage='{current_stage}', step='{current_step}'")
            except KeywordException as e:
                # A connection/temporary blip is expected while a controller reboots; keep
                # polling. Any other KeywordException is a real failure and is re-raised
                # instead of being swallowed until timeout.
                if "connection error or temporary issue" not in str(e).lower():
                    raise
                get_logger().log_debug(f"Connection issue getting strategy stage (system may be rebooting): {e}. Retrying...")

            if time.time() + retry_interval < end_time:
                time.sleep(retry_interval)

        get_logger().log_warning(f"Timed out waiting for strategy stage matching '{stage_keyword}'")
        return False

    def wait_for_stage_step_entity(
        self,
        stage_keyword: str,
        step_keyword: str,
        entity_keywords: Optional[List[str]] = None,
        timeout: int = 7200,
        retry_interval: int = 5,
    ) -> bool:
        """Waits for the applying strategy to reach a specific stage, step, and entity.

        Polls 'sw-deploy-strategy show' and returns True only once ALL of the
        following match on the same reading:
            - current-stage contains ``stage_keyword`` (case-insensitive substring),
            - current-step contains ``step_keyword`` (case-insensitive substring),
            - if ``entity_keywords`` is provided, at least one entity in the
              strategy's current entity-names matches one of the given keywords
              (case-insensitive substring).

        This is stricter than :meth:`wait_for_stage`: it lets a test wait for the
        exact moment the strategy starts a given step (e.g. ``lock-hosts``) on a
        specific host (e.g. ``compute-0`` or ``storage-0``) so an abort can be
        issued at a precise point. It works across topologies:
            - DX / Standard with workers: match entity ``compute-0`` (or ``worker-0``),
            - Standard with dedicated storage: match entity ``storage-0``.

        When ``entity_keywords`` is None or empty, only the stage and step are
        matched (any/no entity is accepted).

        Returns False on timeout or if the strategy reaches a terminal state
        before the stage/step/entity are reached. Connection errors during host
        reboots are tolerated and polling continues.

        Args:
            stage_keyword (str): Substring to match in current-stage (e.g. "sw-upgrade-worker-hosts").
            step_keyword (str): Substring to match in current-step (e.g. "lock-hosts").
            entity_keywords (Optional[List[str]]): Entity name substrings, any of which may
                match an entity in entity-names (e.g. ["compute-0", "storage-0"]). None/empty
                means do not gate on entity.
            timeout (int): The maximum time to wait in seconds.
            retry_interval (int): The time between polling attempts in seconds.

        Returns:
            bool: True if a reading matches stage AND step AND (if requested) entity, False otherwise.

        Example:
            wait_for_stage_step_entity("sw-upgrade-worker-hosts", "lock-hosts", ["compute-0", "worker-0"])
        """
        end_time = time.time() + timeout
        entity_keywords_lower = [e.lower() for e in (entity_keywords or [])]
        get_logger().log_info(f"Waiting up to {timeout}s for strategy stage='{stage_keyword}', step='{step_keyword}', entities={entity_keywords or 'any'}...")
        stage_keyword_lower = stage_keyword.lower()
        step_keyword_lower = step_keyword.lower()

        while time.time() < end_time:
            try:
                output = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
                current_state = output.get_state()
                current_stage = output.get_current_stage() or ""
                current_step = output.get_current_step() or ""
                entity_names = output.get_entity_names()

                stage_matches = stage_keyword_lower in current_stage.lower()
                step_matches = step_keyword_lower in current_step.lower()
                # No entity gating requested -> treat as satisfied. Otherwise require at
                # least one reported entity to contain one of the requested substrings.
                if not entity_keywords_lower:
                    entity_matches = True
                    matched_entity = "any"
                else:
                    matched_entity = next(
                        (name for name in entity_names for kw in entity_keywords_lower if kw in name.lower()),
                        None,
                    )
                    entity_matches = matched_entity is not None

                if stage_matches and step_matches and entity_matches:
                    get_logger().log_info(f"Strategy reached target point: stage='{current_stage}', step='{current_step}', entity='{matched_entity}' (entities={entity_names})")
                    return True

                # Only stop if the apply reached a terminal state without ever hitting the target point.
                if current_state in self._TERMINAL_STATES:
                    get_logger().log_warning(f"Strategy reached terminal state '{current_state}' before reaching stage='{stage_keyword}', step='{step_keyword}', entities={entity_keywords or 'any'}")
                    return False

                get_logger().log_info(f"Waiting for stage='{stage_keyword}', step='{step_keyword}', entities={entity_keywords or 'any'}: state='{current_state}', stage='{current_stage}', step='{current_step}', entity-names={entity_names}")
            except KeywordException as e:
                # A connection/temporary blip is expected while a controller reboots; keep
                # polling. Any other KeywordException is a real failure and is re-raised
                # instead of being swallowed until timeout.
                if "connection error or temporary issue" not in str(e).lower():
                    raise
                get_logger().log_debug(f"Connection issue getting strategy stage (system may be rebooting): {e}. Retrying...")

            if time.time() + retry_interval < end_time:
                time.sleep(retry_interval)

        get_logger().log_warning(f"Timed out waiting for stage='{stage_keyword}', step='{step_keyword}', entities={entity_keywords or 'any'}")
        return False

    def wait_for_nth_host_at_step(self, step_keyword: str, host_ordinal: int = 2, timeout: int = 7200, retry_interval: int = 5) -> bool:
        """Waits until the Nth distinct host reaches a given apply-phase step.

        Polls 'sw-deploy-strategy show' and tracks the ordered sequence of
        distinct hosts seen in entity-names while the current step matches
        ``step_keyword``. Returns True once the host at position ``host_ordinal``
        (1-based) begins that step - i.e. a host different from the earlier ones.

        This is topology-agnostic by design: unlike wait_for_stage_step_entity, it
        does not hardcode a stage name or a host name. It is the right tool for
        "abort while deploying the SECOND host, after the FIRST already rebooted
        into release N" because the stage and host names differ by topology:
            - AIO Duplex/Standard: controllers deploy under 'sw-upgrade-worker-hosts'
              (hosts 'controller-1' then 'controller-0').
            - Dedicated-controller Standard: controllers deploy under
              'sw-upgrade-controllers' (hosts 'controller-1' then 'controller-0').
        In both cases host_ordinal=2 with step 'lock-hosts' lands on the second
        controller once the first is already on N - a genuine mixed state.

        Returns False on timeout or if the strategy reaches a terminal state
        before the Nth host reaches the step. Connection errors during host
        reboots are tolerated and polling continues.

        Args:
            step_keyword (str): Substring to match in current-step (e.g. "lock-hosts").
            host_ordinal (int): 1-based position of the distinct host to wait for (default 2 = second host).
            timeout (int): The maximum time to wait in seconds.
            retry_interval (int): The time between polling attempts in seconds.

        Returns:
            bool: True once the Nth distinct host reaches the step, False otherwise.

        Example:
            wait_for_nth_host_at_step("lock-hosts", host_ordinal=2)
        """
        end_time = time.time() + timeout
        step_keyword_lower = step_keyword.lower()
        # Ordered list of distinct hosts seen entering the target step, in the
        # order the strategy processed them. The Nth entry is the Nth host.
        hosts_seen_at_step: List[str] = []
        get_logger().log_info(f"Waiting up to {timeout}s for host #{host_ordinal} to reach step '{step_keyword}'...")

        while time.time() < end_time:
            try:
                output = self.get_sw_deploy_strategy_show(timeout=120).get_swmanager_sw_deploy_strategy_show()
                current_state = output.get_state()
                current_step = output.get_current_step() or ""
                entity_names = output.get_entity_names()

                if step_keyword_lower in current_step.lower():
                    for host in entity_names:
                        if host not in hosts_seen_at_step:
                            hosts_seen_at_step.append(host)
                            get_logger().log_info(f"Host entered step '{step_keyword}' (#{len(hosts_seen_at_step)}): '{host}' (sequence so far: {hosts_seen_at_step})")

                    if len(hosts_seen_at_step) >= host_ordinal:
                        target_host = hosts_seen_at_step[host_ordinal - 1]
                        get_logger().log_info(f"Host #{host_ordinal} reached step '{step_keyword}': '{target_host}' (sequence: {hosts_seen_at_step})")
                        return True

                # Only stop if the apply reached a terminal state without ever hitting the Nth host.
                if current_state in self._TERMINAL_STATES:
                    get_logger().log_warning(f"Strategy reached terminal state '{current_state}' before host #{host_ordinal} reached step '{step_keyword}' (hosts seen: {hosts_seen_at_step})")
                    return False

                get_logger().log_info(f"Waiting for host #{host_ordinal} at step '{step_keyword}': state='{current_state}', step='{current_step}', entity-names={entity_names}, hosts seen at step={hosts_seen_at_step}")
            except KeywordException as e:
                # A connection/temporary blip is expected while a controller reboots; keep
                # polling. Any other KeywordException is a real failure and is re-raised
                # instead of being swallowed until timeout.
                if "connection error or temporary issue" not in str(e).lower():
                    raise
                get_logger().log_debug(f"Connection issue getting strategy stage (system may be rebooting): {e}. Retrying...")

            if time.time() + retry_interval < end_time:
                time.sleep(retry_interval)

        get_logger().log_warning(f"Timed out waiting for host #{host_ordinal} to reach step '{step_keyword}' (hosts seen: {hosts_seen_at_step})")
        return False
