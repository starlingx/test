"""The grants and the safety finalizer of a host-event case."""

import os
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.applications.reloader.object.reloader_run_state import ReloaderRunState
from keywords.cloud_platform.applications.reloader.reloader_host_event_keywords import ReloaderHostEventKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords

# The classes of destructive operation a host-event case may need. Each is granted by one
# environment variable set to "1"; the default is not granted, so nothing destructive runs by accident.
CLASS_LOCK = "lock"
CLASS_REBOOT = "reboot"
CLASS_SWACT = "swact"
CLASS_BMC_POWER = "bmc-power"
CLASS_RUNNER_PRESENT = "runner-present"
GRANT_VARIABLES: Dict[str, str] = {
    CLASS_LOCK: "RELOADER_ALLOW_LOCK",
    CLASS_REBOOT: "RELOADER_ALLOW_REBOOT",
    CLASS_SWACT: "RELOADER_ALLOW_SWACT",
    CLASS_BMC_POWER: "RELOADER_ALLOW_BMC_POWER",
    CLASS_RUNNER_PRESENT: "RELOADER_RUNNER_PRESENT",
}


class ReloaderHostSafetyKeywords:
    """Count the destructive sends of a case and put the lab back when the case stops.

    The keyword holds what the case did, filled in as it goes, so ``recover`` undoes only that.
    The ``run`` is marked not recovered when a recovery fails, which skips the application
    cleanup of the case; a later case blocks on its own check that every controller is available.
    """

    def __init__(self, run: ReloaderRunState, chassis_power: Optional[Callable[[], Any]] = None):
        """Constructor.

        Args:
            run (ReloaderRunState): the host-event run; it is marked not recovered when a recovery fails.
            chassis_power (Optional[Callable[[], Any]]): returns the chassis power keywords of the host a case may power off.
        """
        self.run = run
        self.chassis_power = chassis_power
        self.sends: List[str] = []
        self.locked_hosts: List[str] = []
        self.powered_off_host: Optional[str] = None
        self.original_active: Optional[str] = None
        self.may_swact = False
        self.baseline_alarm_ids: List[str] = []

    def begin_case(self, original_active: str, baseline_alarm_ids: List[str]) -> None:
        """Record the state the finalizer restores: the active controller, and the alarms the unlock must not wait on.

        Args:
            original_active (str): the active controller before the event.
            baseline_alarm_ids (List[str]): the alarm ids active before the event that the unlock readiness test excludes.
        """
        self.original_active = original_active
        self.may_swact = not self.find_missing_grants([CLASS_SWACT])
        self.baseline_alarm_ids = list(baseline_alarm_ids)

    def get_baseline_alarm_ids(self) -> List[str]:
        """Return the alarm ids the unlock readiness test excludes.

        Returns:
            List[str]: the alarm ids recorded by begin_case.
        """
        return list(self.baseline_alarm_ids)

    def track_lock(self, host_name: str, is_locked: bool) -> None:
        """Record that the case is about to lock a host, or that the host is unlocked again.

        Args:
            host_name (str): the host.
            is_locked (bool): True before the lock is sent, False once the host is unlocked.
        """
        if is_locked:
            self.locked_hosts.append(host_name)
        else:
            self.locked_hosts.remove(host_name)

    def track_power(self, powered_off_host: Optional[str]) -> None:
        """Record the host whose chassis the case is about to power off, or None once it is on again.

        Args:
            powered_off_host (Optional[str]): the host, or None.
        """
        self.powered_off_host = powered_off_host

    @contextmanager
    def guard(self) -> Iterator[None]:
        """Run the case body and, however it ends, restore the lab before any other cleanup.

        A pytest finalizer would run after the finalizers of the reload checks, which use kubectl and
        so need a lab that is back. This runs first.

        Yields:
            None: the case body runs inside the context.
        """
        try:
            yield
        finally:
            self.recover()

    @staticmethod
    def find_missing_grants(required_classes: List[str], environment: Optional[Mapping[str, str]] = None) -> List[str]:
        """List the grants a case needs and the lab owner has not given, as the variables to set to 1.

        Args:
            required_classes (List[str]): the CLASS_* names the case needs.
            environment (Optional[Mapping[str, str]]): the variables to read, the process environment when None.

        Returns:
            List[str]: the variable names to set, empty when everything is granted.
        """
        source = os.environ if environment is None else environment
        return [GRANT_VARIABLES[name] for name in required_classes if source.get(GRANT_VARIABLES[name], "") != "1"]

    def send_once(self, send_name: str) -> None:
        """Record a destructive send and refuse a second one of the same name in this case.

        The log line is what the runner counts in the console log; it is expected once per send.

        Args:
            send_name (str): what is sent and to which target, for example "reboot:controller-0".

        Raises:
            RuntimeError: If the same send was already recorded in this case.
        """
        if send_name in self.sends:
            raise RuntimeError(f"The destructive send '{send_name}' was already made in this case; it is never sent twice")
        self.sends.append(send_name)
        get_logger().log_test_case_step(f"DESTRUCTIVE SEND {send_name}")

    def recover(self) -> None:
        """Recover the lab: chassis on, locked hosts unlocked, platform up, original active controller back.

        The steps run in this order and none is retried by a send. When a step fails the run is
        marked "not recovered", the application cleanup is skipped and the failure is raised to be
        escalated to the lab owner.
        """
        if not self.sends:
            get_logger().log_info("Safety finalizer: the case sent nothing destructive, so there is nothing to recover")
            return
        try:
            self._power_on_chassis()
            active_ssh = ReloaderHostEventKeywords.wait_for_active_ssh()
            for host_name in list(self.locked_hosts):
                get_logger().log_test_case_step(f"DESTRUCTIVE SEND recover-unlock:{host_name}")
                SystemHostLockKeywords(active_ssh).ensure_host_unlocked(host_name, exclude_alarm_ids=self.baseline_alarm_ids)
                self.track_lock(host_name, False)
            ReloaderHostEventKeywords(active_ssh).wait_for_controllers_available()
            self._restore_active_controller(active_ssh)
        except Exception as error:
            self.run.set_recovered(False)
            get_logger().log_error(f"LAB NOT RECOVERED, no further command is sent to the lab; escalate to the lab owner: {type(error).__name__}: {error}")
            raise

    def _power_on_chassis(self) -> None:
        """Power the chassis on when the case powered it off and it is still off."""
        host_name = self.powered_off_host
        if host_name is None or self.chassis_power is None:
            return
        power = self.chassis_power()
        state = power.get_power_state()
        get_logger().log_info(f"Safety finalizer: the chassis of {host_name} reports power state {state}")
        if state != "On":
            get_logger().log_test_case_step(f"DESTRUCTIVE SEND recover-power-on:{host_name}")
            power.power_on()
        self.powered_off_host = None

    def _restore_active_controller(self, ssh_connection: SSHConnection) -> None:
        """Send the one restoring swact when the original active controller changed and swact is authorised.

        Args:
            ssh_connection (SSHConnection): connection to the active controller.

        Raises:
            RuntimeError: If the case already sent its swact to the original controller, because a second swact is never sent.
        """
        original = self.original_active
        active = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
        if original is None or active == original:
            return
        if not self.may_swact:
            get_logger().log_warning(f"The original active controller {original} was not restored: swact is not authorised (active is {active})")
            return
        if f"swact:{original}" in self.sends:
            raise RuntimeError(f"Expected stop: the case already sent its swact to {original} and {active} is active again; the lab owner restores the active controller")
        self.send_once(f"swact:{original}")
        SystemHostSwactKeywords(ssh_connection).ensure_controller_is_active(original)
