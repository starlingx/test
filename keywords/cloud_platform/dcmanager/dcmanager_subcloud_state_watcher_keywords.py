"""Keyword for watching subcloud state transitions across one or more subclouds."""

import time
from typing import List, Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.dcmanager.dcmanager_strategy_step_keywords import DcmanagerStrategyStepKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords

# Deploy operation in-progress states (dcmanager subcloud add / deploy)
DEPLOY_IN_PROGRESS_STATES = ["creating", "pre-install", "installing", "bootstrapping", "configuring", "deploying"]

# Rehome operation in-progress states (dcmanager subcloud add --migrate)
REHOME_IN_PROGRESS_STATES = ["pre-rehome", "rehoming"]

# Enroll operation in-progress states (dcmanager subcloud add --enroll / deploy enroll)
ENROLL_IN_PROGRESS_STATES = ["pre-enroll", "start-enroll-init", "initiating-enroll", "enrolling"]
# Deploy statuses that end a subcloud enroll as failed.
ENROLL_FAILED_STATES = ["pre-enroll-failed", "enroll-failed", "pre-init-enroll-failed", "init-enroll-failed", "config-failed"]

# Backup operation in-progress states (dcmanager subcloud-backup create)
BACKUP_IN_PROGRESS_STATES = ["validating", "pre-backup", "backing-up"]

# Restore operation in-progress states (dcmanager subcloud-backup restore)
RESTORE_IN_PROGRESS_STATES = ["pre-restore", "pre-install", "installing", "restoring"]

# Onsite restore without reinstall states (no assumption about the start state).
# Values match dcmanager consts (DEPLOY_STATE_PRE_RESTORE / _RESTORING /
# _ONSITE_RESTORING / _RESTORE_FAILED / _RESTORE_PREP_FAILED).
ONSITE_RESTORE_IN_PROGRESS_STATES = ["pre-restore", "restoring", "onsite-restoring"]
ONSITE_RESTORE_FAILED_STATES = ["restore-failed", "restore-prep-failed"]
ONSITE_RESTORE_COMPLETE_STATE = "complete"

# Prestage operation in-progress states (dcmanager subcloud prestage)
PRESTAGE_IN_PROGRESS_STATES = ["prestaging-packages", "prestaging-images", "prestaging"]

# Strategy-step in-progress states (dcmanager strategy-step list) common to every
# orchestrated strategy: a step is "initial" once queued and "applying" while it
# runs. This list is intentionally NOT exhaustive - each strategy type also
# reports its own granular phase names while running, for example
# "prestage-precheck" / "prestaging-packages" / "prestaging-images" for
# prestage-strategy and "sw-deploy pre-check" / "create VIM sw-deploy strategy"
# for sw-deploy-strategy. Any state that is neither terminal-success nor
# terminal-failure is treated as still in progress; see watch_strategy_steps().
STRATEGY_STEP_IN_PROGRESS_STATES = ["initial", "applying"]

# Strategy-step terminal success state.
STRATEGY_STEP_COMPLETE_STATE = "complete"


class DcManagerSubcloudStateWatcherKeywords(BaseKeyword):
    """Watches subclouds transition through states until completion or failure.

    Polls dcmanager subcloud list and monitors a specified field until all
    watched subclouds leave their in-progress states and reach either the
    complete state or a failed state.

    Supports watching a single subcloud or a batch of subclouds simultaneously.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the system controller.
        """
        self.ssh_connection = ssh_connection
        self._list_kw = DcManagerSubcloudListKeywords(ssh_connection)
        self._strategy_step_kw = DcmanagerStrategyStepKeywords(ssh_connection)

    def watch_subclouds(
        self,
        subcloud_names: List[str],
        field_to_watch: str,
        in_progress_states: List[str],
        complete_state: str,
        failed_states: Optional[List[str]] = None,
        timeout: int = 4800,
        polling_interval: int = 30,
    ) -> None:
        """Watch multiple subclouds transition through states until all complete or fail.

        Polls dcmanager subcloud list at the specified interval and checks the
        given field for each subcloud. Continues polling while any subcloud is
        in an in-progress state. Raises on failure or timeout.

        Args:
            subcloud_names (List[str]): Names of subclouds to watch.
            field_to_watch (str): Field to monitor. One of: deploy_status,
                availability, sync, backup_status, prestage_status.
            in_progress_states (List[str]): States that indicate the operation
                is still running (e.g. ["creating", "installing", "bootstrapping"]).
            complete_state (str): Target state indicating success (e.g. "complete").
            failed_states (Optional[List[str]]): States indicating failure. If None,
                any state containing "failed" is treated as a failure.
            timeout (int): Maximum seconds to wait for all subclouds. Defaults to 4800.
            polling_interval (int): Seconds between polls. Defaults to 60.

        Raises:
            TimeoutError: If not all subclouds reach a terminal state within timeout.
            Exception: If any subcloud reaches a failed state.
        """
        if not subcloud_names:
            raise ValueError("subcloud_names must not be empty.")

        pending = set(subcloud_names)
        completed = []
        failed = []
        end_time = time.time() + timeout

        get_logger().log_info(f"Watching {len(subcloud_names)} subcloud(s) for '{field_to_watch}' to reach '{complete_state}'")
        get_logger().log_info(f"In-progress states: {in_progress_states}")

        while pending and time.time() < end_time:
            sc_list_output = self._list_kw.get_dcmanager_subcloud_list()
            finished_this_round = []

            for sc_name in pending:
                if not sc_list_output.is_subcloud_in_output(sc_name):
                    continue

                sc_obj = sc_list_output.get_subcloud_by_name(sc_name)
                current_state = self._get_field_value(sc_obj, field_to_watch)

                if current_state == complete_state:
                    get_logger().log_info(f"Subcloud '{sc_name}' reached '{complete_state}'")
                    completed.append(sc_name)
                    finished_this_round.append(sc_name)
                elif self._is_failed_state(current_state, failed_states):
                    get_logger().log_info(f"Subcloud '{sc_name}' entered failed state: '{current_state}'")
                    failed.append((sc_name, current_state))
                    finished_this_round.append(sc_name)
                elif current_state not in in_progress_states:
                    get_logger().log_info(f"Subcloud '{sc_name}' in unexpected state: '{current_state}'")
                    failed.append((sc_name, current_state))
                    finished_this_round.append(sc_name)

            for sc_name in finished_this_round:
                pending.remove(sc_name)

            if pending:
                self._log_status_summary(sc_list_output, pending, field_to_watch, len(completed), failed)
                time.sleep(polling_interval)

        if pending:
            msg = f"Timed out waiting for subclouds to reach '{complete_state}'. Still pending: {sorted(pending)}"
            get_logger().log_error(msg)
            raise TimeoutError(msg)

        if failed:
            failed_summary = ", ".join([f"{name} ({state})" for name, state in failed])
            msg = f"Subclouds failed: {failed_summary}"
            get_logger().log_error(msg)
            raise Exception(msg)

        get_logger().log_info(f"All {len(completed)} subcloud(s) reached '{complete_state}'")

    def watch_single_subcloud(
        self,
        subcloud_name: str,
        field_to_watch: str,
        in_progress_states: List[str],
        complete_state: str,
        failed_states: Optional[List[str]] = None,
        timeout: int = 4800,
        polling_interval: int = 60,
    ) -> None:
        """Watch a single subcloud transition through states.

        Convenience wrapper around watch_subclouds for single subcloud operations.

        Args:
            subcloud_name (str): Name of the subcloud to watch.
            field_to_watch (str): Field to monitor.
            in_progress_states (List[str]): States indicating operation is running.
            complete_state (str): Target success state.
            failed_states (Optional[List[str]]): States indicating failure.
            timeout (int): Maximum seconds to wait. Defaults to 4800.
            polling_interval (int): Seconds between polls. Defaults to 60.

        Raises:
            TimeoutError: If the subcloud doesn't reach a terminal state within timeout.
            Exception: If the subcloud reaches a failed state.
        """
        self.watch_subclouds(
            subcloud_names=[subcloud_name],
            field_to_watch=field_to_watch,
            in_progress_states=in_progress_states,
            complete_state=complete_state,
            failed_states=failed_states,
            timeout=timeout,
            polling_interval=polling_interval,
        )

    def wait_for_enroll_complete_and_online(self, subcloud_name: str, complete_timeout: int = 4800, online_timeout: int = 900) -> None:
        """Wait for a subcloud enroll to complete, then for the subcloud to be online.

        Logs one line per state change. Fails as soon as the deploy status reaches an
        enroll failure state. After the enroll completes, an 'offline' subcloud is waited
        on, not failed, because it can be offline for a while before it comes online.

        Args:
            subcloud_name (str): Name of the subcloud being enrolled.
            complete_timeout (int): Maximum seconds to wait for the deploy status to be 'complete'. Defaults to 4800.
            online_timeout (int): Maximum seconds to wait for the availability to be 'online'. Defaults to 900.
        """
        self.watch_single_subcloud_log_on_change(subcloud_name, field_to_watch="deploy_status", complete_state="complete", failed_states=ENROLL_FAILED_STATES, timeout=complete_timeout)
        self.watch_single_subcloud_log_on_change(subcloud_name, field_to_watch="availability", complete_state="online", failed_states=[], timeout=online_timeout)

    def watch_single_subcloud_log_on_change(
        self,
        subcloud_name: str,
        field_to_watch: str,
        complete_state: str,
        failed_states: Optional[List[str]] = None,
        timeout: int = 4800,
        polling_interval: int = 30,
    ) -> float:
        """Poll a subcloud field quietly, logging only when the value changes.

        Unlike watch_single_subcloud (which logs a status summary every poll),
        this logs one line per transition, so the run output reads as a clean
        timeline of phases. Still polls (dcmanager has no event stream); it just
        suppresses the unchanged reads. Any value that is neither the complete
        state nor a failed state is treated as still in progress, so no explicit
        in-progress list is required.

        Args:
            subcloud_name (str): Name of the subcloud to watch.
            field_to_watch (str): Field to monitor (deploy_status, availability,
                sync, management, backup_status, prestage_status).
            complete_state (str): Target value that ends the watch successfully.
            failed_states (Optional[List[str]]): Values that end the watch with a
                failure. If None, any value containing "failed" is a failure.
            timeout (int): Maximum seconds to wait. Defaults to 4800.
            polling_interval (int): Seconds between polls. Defaults to 30.

        Returns:
            float: Seconds elapsed from the first observed state to complete_state.

        Raises:
            TimeoutError: If complete_state is not reached within timeout.
            Exception: If a failed state is observed.
        """
        start_time = time.time()
        end_time = start_time + timeout
        last_state = None

        get_logger().log_info(f"Watching '{subcloud_name}' {field_to_watch} until '{complete_state}' (logging only on change)")

        while time.time() < end_time:
            sc_list_output = self._list_kw.get_dcmanager_subcloud_list()
            if sc_list_output.is_subcloud_in_output(subcloud_name):
                sc_obj = sc_list_output.get_subcloud_by_name(subcloud_name)
                current_state = self._get_field_value(sc_obj, field_to_watch)

                if current_state != last_state:
                    elapsed = time.time() - start_time
                    get_logger().log_info(f"[{elapsed:7.1f}s] {subcloud_name} {field_to_watch}: {last_state or '(start)'} -> {current_state}")
                    last_state = current_state

                if current_state == complete_state:
                    return time.time() - start_time
                if self._is_failed_state(current_state, failed_states):
                    raise Exception(f"Subcloud '{subcloud_name}' {field_to_watch} entered failed state '{current_state}'")

            time.sleep(polling_interval)

        raise TimeoutError(f"Subcloud '{subcloud_name}' {field_to_watch} did not reach '{complete_state}' within {timeout}s (last: {last_state})")

    def watch_strategy_steps(
        self,
        subcloud_names: List[str],
        in_progress_states: Optional[List[str]] = None,
        complete_state: str = STRATEGY_STEP_COMPLETE_STATE,
        failed_states: Optional[List[str]] = None,
        timeout: int = 4800,
        polling_interval: int = 30,
    ) -> None:
        """Watch dcmanager strategy-step progress until all watched subclouds complete or fail.

        Polls ``dcmanager strategy-step list`` at the specified interval and
        monitors the per-subcloud step state. Continues polling while any watched
        subcloud's step is in an in-progress state, and raises on failure or
        timeout. This is the strategy-step analogue of ``watch_subclouds`` and is
        shared by the orchestrated strategies (sw-deploy-strategy,
        kube-upgrade-strategy, prestage-strategy), which all expose the same
        step-state model.

        Args:
            subcloud_names (List[str]): Names of subclouds (strategy-step "cloud"
                entries) to watch.
            in_progress_states (Optional[List[str]]): Known in-progress states,
                used for logging only. Defaults to
                STRATEGY_STEP_IN_PROGRESS_STATES (["initial", "applying"]).
                States outside this list that are neither the complete state nor
                a failed state are also treated as in progress, since each
                strategy type reports its own granular phase names.
            complete_state (str): Target state indicating success. Defaults to
                "complete".
            failed_states (Optional[List[str]]): States indicating failure. If
                None, any state containing "failed" or "aborted" is treated as a
                failure.
            timeout (int): Maximum seconds to wait for all subclouds. Defaults to 4800.
            polling_interval (int): Seconds between polls. Defaults to 30.

        Raises:
            ValueError: If subcloud_names is empty.
            TimeoutError: If not all subclouds reach a terminal state within timeout.
            Exception: If any subcloud's strategy step reaches a failed state.
        """
        if not subcloud_names:
            raise ValueError("subcloud_names must not be empty.")

        if in_progress_states is None:
            in_progress_states = STRATEGY_STEP_IN_PROGRESS_STATES

        pending = set(subcloud_names)
        completed = []
        failed = []
        end_time = time.time() + timeout

        get_logger().log_info(f"Watching strategy steps for {len(subcloud_names)} subcloud(s) to reach '{complete_state}'")
        get_logger().log_info(f"In-progress states: {in_progress_states}")

        while pending and time.time() < end_time:
            step_states = self._get_strategy_step_states()
            finished_this_round = []

            for sc_name in pending:
                # A step may not have been created yet for this subcloud; keep waiting.
                if sc_name not in step_states:
                    continue

                current_state = step_states[sc_name]

                if current_state == complete_state:
                    get_logger().log_info(f"Subcloud '{sc_name}' strategy step reached '{complete_state}'")
                    completed.append(sc_name)
                    finished_this_round.append(sc_name)
                elif self._is_failed_state(current_state, failed_states):
                    get_logger().log_info(f"Subcloud '{sc_name}' strategy step entered failed state: '{current_state}'")
                    failed.append((sc_name, current_state))
                    finished_this_round.append(sc_name)
                elif current_state not in in_progress_states:
                    # Not terminal-success and not terminal-failure, so the step
                    # is still running through one of the strategy's own granular
                    # phases (e.g. "prestage-precheck"). Keep waiting instead of
                    # declaring a failure; the timeout is the safety net.
                    get_logger().log_debug(f"Subcloud '{sc_name}' strategy step in non-terminal state: '{current_state}'")

            for sc_name in finished_this_round:
                pending.remove(sc_name)

            if pending:
                self._log_strategy_step_summary(step_states, pending, len(completed), failed)
                time.sleep(polling_interval)

        if pending:
            msg = f"Timed out waiting for strategy steps to reach '{complete_state}'. Still pending: {sorted(pending)}"
            get_logger().log_error(msg)
            raise TimeoutError(msg)

        if failed:
            failed_summary = ", ".join([f"{name} ({state})" for name, state in failed])
            msg = f"Strategy steps failed: {failed_summary}"
            get_logger().log_error(msg)
            raise Exception(msg)

        get_logger().log_info(f"All {len(completed)} subcloud(s) strategy steps reached '{complete_state}'")

    def watch_strategy_steps_for_window(
        self,
        subcloud_names: List[str],
        window: int,
        expect_failure: bool = False,
        failed_states: Optional[List[str]] = None,
        polling_interval: int = 30,
    ) -> dict:
        """Watch dcmanager strategy-step progress for a window and assert on failure.

        Bounded counterpart of ``watch_strategy_steps``, for the cases where the
        outcome under test is whether a step fails early rather than whether it
        eventually completes. Waiting for the complete state is not usable there:
        a step reaches 'applying' long before the work being judged has run, so a
        single state read would pass even when the step is about to fail, while
        waiting for 'complete' would mean running the whole operation.

        Args:
            subcloud_names (List[str]): Names of subclouds (strategy-step "cloud"
                entries) to watch.
            window (int): How long (seconds) to watch before concluding.
            expect_failure (bool): When False, a failed state raises and surviving
                the window is the success condition. When True, a failed state
                ends the watch successfully and surviving the window raises.
            failed_states (Optional[List[str]]): States indicating failure. If
                None, any state containing "failed" or "aborted" is treated as a
                failure.
            polling_interval (int): Seconds between polls. Defaults to 30.

        Returns:
            dict: Mapping of subcloud name to its last observed step state.
                Subclouds without a step entry yet are absent.

        Raises:
            ValueError: If subcloud_names is empty.
            Exception: If a step fails while expect_failure is False, or if no
                step fails within the window while expect_failure is True.
        """
        if not subcloud_names:
            raise ValueError("subcloud_names must not be empty.")

        watched = set(subcloud_names)
        end_time = time.time() + window
        last_states = {}

        expectation = "a failure" if expect_failure else "no failure"
        get_logger().log_info(f"Watching strategy steps for {len(subcloud_names)} subcloud(s) for {window}s, expecting {expectation}")

        while True:
            step_states = self._get_strategy_step_states()
            last_states = {name: state for name, state in step_states.items() if name in watched}

            for sc_name, current_state in last_states.items():
                if self._is_failed_state(current_state, failed_states):
                    if expect_failure:
                        get_logger().log_info(f"Subcloud '{sc_name}' strategy step failed as expected: '{current_state}'")
                        return last_states
                    details = self._strategy_step_kw.get_dcmanager_strategy_step_show(sc_name).get_dcmanager_strategy_step_show().get_details() or ""
                    msg = f"Subcloud '{sc_name}' strategy step entered failed state '{current_state}': {details}"
                    get_logger().log_error(msg)
                    raise Exception(msg)

            if time.time() >= end_time:
                break

            time.sleep(polling_interval)

        if expect_failure:
            msg = f"No strategy step failed within {window}s. Last states: {last_states}"
            get_logger().log_error(msg)
            raise Exception(msg)

        get_logger().log_info(f"No strategy step failed within {window}s. Last states: {last_states}")
        return last_states

    def _get_strategy_step_states(self) -> dict:
        """Poll ``dcmanager strategy-step list`` and map each subcloud to its step state.

        Returns:
            dict: Mapping of subcloud name (strategy-step "cloud") to its current
                step state. Subclouds without a step entry are simply absent.
        """
        step_list = self._strategy_step_kw.get_dcmanager_strategy_step_list().get_dcmanager_strategy_step_list()
        return {step.get_cloud(): step.get_state() for step in step_list}

    @staticmethod
    def _get_field_value(sc_obj: object, field_to_watch: str) -> str:
        """Get the value of the specified field from a subcloud list object.

        Args:
            sc_obj (object): DcManagerSubcloudListObject instance.
            field_to_watch (str): Field name to retrieve.

        Returns:
            str: Current value of the field.

        Raises:
            ValueError: If the field is not supported.
        """
        field_map = {
            "deploy_status": "get_deploy_status",
            "availability": "get_availability",
            "sync": "get_sync",
            "management": "get_management",
            "backup_status": "get_backup_status",
            "prestage_status": "get_prestage_status",
        }
        getter_name = field_map.get(field_to_watch)
        if getter_name is None:
            raise ValueError(f"Unsupported field_to_watch: '{field_to_watch}'. Supported: {list(field_map.keys())}")
        return getattr(sc_obj, getter_name)()

    @staticmethod
    def _is_failed_state(state: str, failed_states: Optional[List[str]]) -> bool:
        """Determine if a state is a failure state.

        Args:
            state (str): Current state to check.
            failed_states (Optional[List[str]]): Explicit list of failed states,
                or None to use the default heuristic.

        Returns:
            bool: True if the state is a failure.
        """
        if failed_states is not None:
            return state in failed_states
        # "aborted" is terminal but does not contain "failed", so it must be
        # matched explicitly; otherwise an aborted step would be mistaken for
        # work still in progress and only surface as a timeout.
        return "failed" in state or "aborted" in state

    @staticmethod
    def _log_status_summary(sc_list_output: object, pending: set, field_to_watch: str, completed_count: int, failed: list) -> None:
        """Log an aggregated status summary of all watched subclouds.

        Args:
            sc_list_output (object): DcManagerSubcloudListOutput instance.
            pending (set): Set of subcloud names still being watched.
            field_to_watch (str): Field being monitored.
            completed_count (int): Number of subclouds that have already completed.
            failed (list): List of (name, state) tuples for failed subclouds.
        """
        state_counts = {}
        for sc_name in sorted(pending):
            if sc_list_output.is_subcloud_in_output(sc_name):
                sc_obj = sc_list_output.get_subcloud_by_name(sc_name)
                state = DcManagerSubcloudStateWatcherKeywords._get_field_value(sc_obj, field_to_watch)
                state_counts[state] = state_counts.get(state, 0) + 1

        for _, fail_state in failed:
            state_counts[fail_state] = state_counts.get(fail_state, 0) + 1

        total = len(pending) + completed_count + len(failed)
        summary_lines = [f"Operation: In-progress | Total: {total}"]
        if completed_count > 0:
            summary_lines.append(f"  completed = {completed_count}")
        for state, count in sorted(state_counts.items()):
            summary_lines.append(f"  {state} = {count}")

        get_logger().log_info("\n".join(summary_lines))

    @staticmethod
    def _log_strategy_step_summary(step_states: dict, pending: set, completed_count: int, failed: list) -> None:
        """Log an aggregated status summary of the watched strategy steps.

        Mirrors _log_status_summary but sources state from the strategy-step
        state map rather than the subcloud list output.

        Args:
            step_states (dict): Mapping of subcloud name to current step state.
            pending (set): Set of subcloud names still being watched.
            completed_count (int): Number of subclouds whose step already completed.
            failed (list): List of (name, state) tuples for failed subclouds.
        """
        state_counts = {}
        for sc_name in sorted(pending):
            if sc_name in step_states:
                state = step_states[sc_name]
                state_counts[state] = state_counts.get(state, 0) + 1
            else:
                state_counts["(no step yet)"] = state_counts.get("(no step yet)", 0) + 1

        for _, fail_state in failed:
            state_counts[fail_state] = state_counts.get(fail_state, 0) + 1

        total = len(pending) + completed_count + len(failed)
        summary_lines = [f"Strategy steps: In-progress | Total: {total}"]
        if completed_count > 0:
            summary_lines.append(f"  completed = {completed_count}")
        for state, count in sorted(state_counts.items()):
            summary_lines.append(f"  {state} = {count}")

        get_logger().log_info("\n".join(summary_lines))
