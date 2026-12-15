"""Keywords that finish a subcloud restore on the subcloud side.

An install-based restore of a multi-controller subcloud only reinstalls and
restores controller-0. The remaining hosts are reinstalled and unlocked from the
subcloud, then 'system restore-complete' ends the restore.

The same keyword handles one subcloud or many. Subclouds move through the stages
independently in one polling loop, so one subcloud can be unlocking while another
is still reinstalling. Each poll logs per-stage progress (e.g. 3/5 reinstalled).
"""

import time
from typing import Dict, List, Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.backup_restore.system_restore_complete_keywords import SystemRestoreCompleteKeywords
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.dcmanager.objects.subcloud_post_restore_stage_enum import SubcloudPostRestoreStageEnum
from keywords.cloud_platform.dcmanager.objects.subcloud_post_restore_state_object import SubcloudPostRestoreStateObject
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.objects.system_host_output import SystemHostOutput
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords

# 250.008: restore in progress. Cleared by 'system restore-complete', so it is
# expected while waiting for the other alarms to clear.
RESTORE_IN_PROGRESS_ALARM_ID = SystemRestoreCompleteKeywords.RESTORE_IN_PROGRESS_ALARM_ID
# 750.006: automatic configuration pending, raised while hosts come back after a restore.
DEFAULT_IGNORED_ALARM_IDS = [RESTORE_IN_PROGRESS_ALARM_ID, "750.006"]

# A reinstalled host must go offline and come back online within this time.
REINSTALL_TIMEOUT_SECONDS = 1800
# 'system host-unlock' must be accepted within this time after the hosts are ready.
UNLOCK_ACCEPTED_TIMEOUT_SECONDS = 600
# Hosts must reach unlocked/enabled/available within this time after the unlock.
UNLOCK_TIMEOUT_SECONDS = 2800
ALARMS_CLEAR_TIMEOUT_SECONDS = 1800
# 'system restore-complete' is refused (exit 0, no effect) until the rook-ceph
# recovery finishes. The subcloud stays in WAITING_ALARMS and retries meanwhile.
ROOK_CEPH_RECOVERY_TIMEOUT_SECONDS = 2400
RESTORE_COMPLETE_TIMEOUT_SECONDS = 1800
POLLING_INTERVAL_SECONDS = 30

STAGE_TIMEOUTS = {
    SubcloudPostRestoreStageEnum.REINSTALL_TRIGGERED: REINSTALL_TIMEOUT_SECONDS,
    SubcloudPostRestoreStageEnum.REINSTALLING: REINSTALL_TIMEOUT_SECONDS,
    SubcloudPostRestoreStageEnum.REINSTALLED: UNLOCK_ACCEPTED_TIMEOUT_SECONDS,
    SubcloudPostRestoreStageEnum.UNLOCKING: UNLOCK_TIMEOUT_SECONDS,
    SubcloudPostRestoreStageEnum.WAITING_ALARMS: max(ALARMS_CLEAR_TIMEOUT_SECONDS, ROOK_CEPH_RECOVERY_TIMEOUT_SECONDS),
    SubcloudPostRestoreStageEnum.RESTORE_COMPLETING: RESTORE_COMPLETE_TIMEOUT_SECONDS,
}


class SubcloudPostRestoreKeywords(BaseKeyword):
    """Finish a restore on one or more subclouds: reinstall, unlock, restore-complete."""

    def complete_subcloud_restore(self, subcloud_name: str, reinstall_hosts: List[str], ignored_alarm_ids: Optional[List[str]] = None) -> None:
        """Finish the restore of a single subcloud.

        Args:
            subcloud_name (str): Restored subcloud.
            reinstall_hosts (List[str]): Hosts to reinstall (e.g. ["controller-1"]). Empty to skip the reinstall.
            ignored_alarm_ids (Optional[List[str]]): Alarms that do not block restore-complete. Defaults to DEFAULT_IGNORED_ALARM_IDS.
        """
        self.complete_subclouds_restore({subcloud_name: reinstall_hosts}, ignored_alarm_ids)

    def complete_subclouds_restore(self, reinstall_hosts_by_subcloud: Dict[str, List[str]], ignored_alarm_ids: Optional[List[str]] = None) -> None:
        """Finish the restore of several subclouds in parallel.

        Each subcloud goes through these stages on its own:
        1. 'system host-reinstall' for each host to reinstall
        2. Wait for the hosts to go offline and come back online (within 30 minutes)
        3. 'system host-unlock' for every host that is still locked
        4. Wait for all hosts to be unlocked/enabled/available and alarms to clear
        5. 'system restore-complete' and wait for the restore alarm to clear

        Args:
            reinstall_hosts_by_subcloud (Dict[str, List[str]]): Subcloud name mapped to the hosts to reinstall.
            ignored_alarm_ids (Optional[List[str]]): Alarms that do not block restore-complete. Defaults to DEFAULT_IGNORED_ALARM_IDS.

        Raises:
            ValueError: If no subclouds are given.
            KeywordException: If any subcloud fails or times out in a stage.
        """
        if not reinstall_hosts_by_subcloud:
            raise ValueError("reinstall_hosts_by_subcloud must not be empty.")
        ignored = ignored_alarm_ids if ignored_alarm_ids is not None else DEFAULT_IGNORED_ALARM_IDS

        states = [SubcloudPostRestoreStateObject(name, LabConnectionKeywords().get_subcloud_ssh(name), hosts) for name, hosts in reinstall_hosts_by_subcloud.items()]
        get_logger().log_info(f"Completing restore on {len(states)} subcloud(s): {sorted(reinstall_hosts_by_subcloud)}")

        for state in states:
            self._start(state)

        while not all(state.is_finished() for state in states):
            for state in states:
                if not state.is_finished():
                    self._advance(state, ignored)
            self._log_progress(states)
            if not all(state.is_finished() for state in states):
                time.sleep(POLLING_INTERVAL_SECONDS)

        failed = [state for state in states if state.get_stage() == SubcloudPostRestoreStageEnum.FAILED]
        if failed:
            msg = f"Subcloud post-restore failed: {', '.join(str(state) for state in failed)}"
            get_logger().log_error(msg)
            raise KeywordException(msg)
        get_logger().log_info(f"All {len(states)} subcloud(s) completed the restore")

    def _start(self, state: SubcloudPostRestoreStateObject) -> None:
        """Trigger the reinstall, or go straight to unlock if nothing needs reinstalling.

        Args:
            state (SubcloudPostRestoreStateObject): Subcloud to start.
        """
        if not state.get_reinstall_hosts():
            state.set_stage(SubcloudPostRestoreStageEnum.REINSTALLED)
            return
        ssh = state.get_ssh_connection()
        for host_name in state.get_reinstall_hosts():
            get_logger().log_info(f"{state.get_subcloud_name()}: system host-reinstall {host_name}")
            ssh.send(source_openrc(f"system host-reinstall {host_name}"))
            if ssh.get_return_code() != 0:
                state.set_failed(f"'system host-reinstall {host_name}' failed")
                return
        state.set_stage(SubcloudPostRestoreStageEnum.REINSTALL_TRIGGERED)

    def _advance(self, state: SubcloudPostRestoreStateObject, ignored_alarm_ids: List[str]) -> None:
        """Check one subcloud once and move it to the next stage when ready.

        Args:
            state (SubcloudPostRestoreStateObject): Subcloud to check.
            ignored_alarm_ids (List[str]): Alarms that do not block restore-complete.
        """
        stage = state.get_stage()
        timeout = STAGE_TIMEOUTS.get(stage)
        if timeout is not None and state.get_stage_elapsed_seconds() > timeout:
            state.set_failed(f"timed out after {timeout}s in stage '{stage.value}'")
            return

        ssh = state.get_ssh_connection()
        # The subcloud controller or its services can be briefly unreachable while
        # hosts reboot; treat that as "not ready yet" and check again next poll.
        try:
            if stage == SubcloudPostRestoreStageEnum.RESTORE_COMPLETING:
                if not AlarmListKeywords(ssh).is_alarm_present(RESTORE_IN_PROGRESS_ALARM_ID):
                    state.set_stage(SubcloudPostRestoreStageEnum.COMPLETE)
                return

            if stage == SubcloudPostRestoreStageEnum.WAITING_ALARMS:
                blocking = [alarm.get_alarm_id() for alarm in AlarmListKeywords(ssh).alarm_list() if alarm.get_alarm_id() not in ignored_alarm_ids]
                if not blocking:
                    self._restore_complete(state)
                return

            hosts = SystemHostListKeywords(ssh).get_system_host_list()
        except Exception as error:
            get_logger().log_info(f"{state.get_subcloud_name()}: query failed in stage '{stage.value}', retrying next poll: {error}")
            return

        if stage == SubcloudPostRestoreStageEnum.REINSTALL_TRIGGERED:
            # The host leaves 'online' once the reinstall starts. After a restore it may
            # already be 'power-off'/'offline', which also counts as reinstalling.
            if all(self._get_availability(hosts, host_name) != "online" for host_name in state.get_reinstall_hosts()):
                state.set_stage(SubcloudPostRestoreStageEnum.REINSTALLING)
        elif stage == SubcloudPostRestoreStageEnum.REINSTALLING:
            if all(self._is_reinstalled(hosts, host_name) for host_name in state.get_reinstall_hosts()):
                state.set_stage(SubcloudPostRestoreStageEnum.REINSTALLED)
                self._unlock_locked_hosts(state, hosts)
        elif stage == SubcloudPostRestoreStageEnum.REINSTALLED:
            self._unlock_locked_hosts(state, hosts)
        elif stage == SubcloudPostRestoreStageEnum.UNLOCKING:
            if all(host.is_host_healthy() for host in hosts.get_hosts()):
                state.set_stage(SubcloudPostRestoreStageEnum.WAITING_ALARMS)

    def _unlock_locked_hosts(self, state: SubcloudPostRestoreStateObject, hosts: SystemHostOutput) -> None:
        """Send 'system host-unlock' for every host that is still locked.

        The unlock can be refused while the host is still settling (non-zero return
        code). The subcloud then stays in REINSTALLED and the unlock is retried on the
        next poll, until the REINSTALLED stage timeout.

        Args:
            state (SubcloudPostRestoreStateObject): Subcloud whose hosts are unlocked.
            hosts (SystemHostOutput): Current host list.
        """
        ssh = state.get_ssh_connection()
        for host in hosts.get_hosts():
            if host.get_administrative() != "locked":
                continue
            get_logger().log_info(f"{state.get_subcloud_name()}: system host-unlock {host.get_host_name()}")
            ssh.send(source_openrc(f"system host-unlock {host.get_host_name()}"))
            if ssh.get_return_code() != 0:
                get_logger().log_info(f"{state.get_subcloud_name()}: unlock of {host.get_host_name()} not accepted yet, retrying next poll")
                return
        state.set_stage(SubcloudPostRestoreStageEnum.UNLOCKING)

    def _restore_complete(self, state: SubcloudPostRestoreStateObject) -> None:
        """Send 'system restore-complete'.

        Args:
            state (SubcloudPostRestoreStateObject): Subcloud to complete.
        """
        ssh = state.get_ssh_connection()
        get_logger().log_info(f"{state.get_subcloud_name()}: system restore-complete")
        output = ssh.send(source_openrc("system restore-complete"))
        if ssh.get_return_code() != 0:
            state.set_failed("'system restore-complete' failed")
            return
        output_text = "".join(output) if isinstance(output, list) else str(output)
        # The command exits 0 without completing anything while the rook-ceph
        # recovery runs. Stay in WAITING_ALARMS and send it again on the next poll.
        if SystemRestoreCompleteKeywords.ROOK_CEPH_NOT_READY_MESSAGE in output_text:
            get_logger().log_info(f"{state.get_subcloud_name()}: rook-ceph recovery not complete yet, retrying restore-complete next poll")
            return
        state.set_stage(SubcloudPostRestoreStageEnum.RESTORE_COMPLETING)

    @staticmethod
    def _get_availability(hosts: SystemHostOutput, host_name: str) -> str:
        """Get a host's availability.

        Args:
            hosts (SystemHostOutput): Host list.
            host_name (str): Host to look up.

        Returns:
            str: Host availability.
        """
        return hosts.get_host(host_name).get_availability()

    @staticmethod
    def _is_reinstalled(hosts: SystemHostOutput, host_name: str) -> bool:
        """Check that a reinstalled host is back online and still locked.

        Args:
            hosts (SystemHostOutput): Host list.
            host_name (str): Host to check.

        Returns:
            bool: True if the host is online, locked and disabled.
        """
        host = hosts.get_host(host_name)
        return host.get_availability() == "online" and host.get_administrative() == "locked" and host.get_operational() == "disabled"

    @staticmethod
    def _log_progress(states: List[SubcloudPostRestoreStateObject]) -> None:
        """Log how many subclouds passed each stage.

        Args:
            states (List[SubcloudPostRestoreStateObject]): All tracked subclouds.
        """
        order = list(SubcloudPostRestoreStageEnum)
        total = len(states)
        reinstalling = [state for state in states if state.get_reinstall_hosts()]

        def passed(stage: SubcloudPostRestoreStageEnum, group: List[SubcloudPostRestoreStateObject]) -> int:
            return sum(1 for state in group if state.get_stage() != SubcloudPostRestoreStageEnum.FAILED and state.get_stage() is not None and order.index(state.get_stage()) >= order.index(stage))

        failed = sum(1 for state in states if state.get_stage() == SubcloudPostRestoreStageEnum.FAILED)
        summary = [
            f"reinstalled {passed(SubcloudPostRestoreStageEnum.REINSTALLED, reinstalling)}/{len(reinstalling)}",
            f"unlocked {passed(SubcloudPostRestoreStageEnum.WAITING_ALARMS, states)}/{total}",
            f"restore-complete {passed(SubcloudPostRestoreStageEnum.COMPLETE, states)}/{total}",
        ]
        if failed:
            summary.append(f"failed {failed}/{total}")
        get_logger().log_info(f"Post-restore progress: {' | '.join(summary)}")
        get_logger().log_info("Per subcloud: " + ", ".join(str(state) for state in states))
