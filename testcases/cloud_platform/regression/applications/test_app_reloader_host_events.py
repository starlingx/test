"""Host-event regression tests for the reloader platform application: Reloader must keep working around host events.

Every case proves Reloader with the reload check before the event and again after it, each time
with its own phase label, then reads that the host booted exactly once. Every case sends
destructive commands to a shared lab, so each one FAILS with a BLOCKED message unless the lab owner's grant is
given for its class of operation, by an environment variable set to 1 (default: not granted). A pipeline
passes the grants it has, or deselects the cases it has no grant for (-k or markers):

    RELOADER_ALLOW_LOCK            lock and unlock of a controller
    RELOADER_ALLOW_REBOOT          graceful and forced reboot
    RELOADER_ALLOW_SWACT           swact of the active controller
    RELOADER_ALLOW_BMC_POWER       chassis power off and on through the BMC
    RELOADER_RUNNER_PRESENT        a person is present to recover a simplex lab without a BMC

The tests never send a BMC recovery reset. A hung simplex reboot is recovered by hand, with a reset
the lab owner authorises at run time, which is why the simplex case needs a reachable BMC or a person present.

The no-wait reboot and the Redfish requests are sent once. The lock, unlock and swact keywords may
send again after a rejection, so the log line "DESTRUCTIVE SEND" marks each send and the runner
counts the sends in the console log. Each case body runs inside the safety guard, which puts the
lab back before the reload checks clean up with kubectl. A finalizer registered before
the case installs anything removes the application at the end if the case installed it.
"""

from typing import Any, Callable, List, Optional, Tuple

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.bmc.redfish.chassis.power.redfish_chassis_power_keywords import RedFishChassisPowerKeywords
from keywords.cloud_platform.applications.reloader.reloader_host_event_keywords import ReloaderHostEventKeywords
from keywords.cloud_platform.applications.reloader.reloader_host_safety_keywords import CLASS_BMC_POWER, CLASS_LOCK, CLASS_REBOOT, CLASS_RUNNER_PRESENT, CLASS_SWACT, ReloaderHostSafetyKeywords
from keywords.cloud_platform.applications.reloader.reloader_lifecycle_keywords import ReloaderLifecycleKeywords
from keywords.cloud_platform.applications.reloader.reloader_state_keywords import ReloaderStateKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.upgrade.application_health_keywords import ApplicationHealthKeywords
from keywords.cloud_platform.upgrade.reloader_restart_keywords import ReloaderRestartKeywords

APP_NAME = ReloaderLifecycleKeywords.APP_NAME
APP_NAMESPACE = ReloaderStateKeywords.NAMESPACE
# Alarms the unlock readiness test waits on; the ones active at the start are excluded for the unlock.
UNLOCK_ALARM_IDS = ("250.001", "750.006")
APPLY_IN_PROGRESS_ALARM_ID = "750.004"
# Bounds of poll loops. Assumptions, none measured for this application.
HOST_RETURN_TIMEOUT_SECONDS = 1800
POWER_OFF_TIMEOUT_SECONDS = 120
POWER_POLL_SECONDS = 5


def block_unless_authorised(required_classes: List[str]) -> None:
    """Fail the case with a BLOCKED message, sending nothing, when a required grant is missing.

    Args:
        required_classes (List[str]): the CLASS_* names the case needs.
    """
    missing = ReloaderHostSafetyKeywords.find_missing_grants(required_classes)
    if missing:
        ReloaderLifecycleKeywords.fail_blocked(f"the lab owner has not authorised this case; set {', '.join(missing)}=1 once it has")


def start_case(request: FixtureRequest, chassis_power: Optional[Callable[[], Any]] = None) -> ReloaderHostSafetyKeywords:
    """Start the case's run, which removes the application at the end when the case installed it, and return its safety keywords.

    A case that finds a controller not unlocked, enabled and available, as an earlier case that failed to
    recover leaves it, fails with a BLOCKED message before it sends anything.

    Args:
        request (FixtureRequest): the pytest request.
        chassis_power (Optional[Callable[[], Any]]): returns the chassis power keywords of the host a case may power off.

    Returns:
        ReloaderHostSafetyKeywords: the safety keywords; the case body runs inside their guard.
    """
    run_state = ReloaderLifecycleKeywords.start_run(request)
    if not ReloaderHostEventKeywords(LabConnectionKeywords().get_active_controller_ssh()).are_controllers_available():
        ReloaderLifecycleKeywords.fail_blocked("a controller is not unlocked, enabled and available, so an earlier case may have left the lab not recovered; no destructive command was sent: ask the lab owner to recover the lab, then run the case again")
    return ReloaderHostSafetyKeywords(run_state, chassis_power)


def prove_before_event(request: FixtureRequest, safety: ReloaderHostSafetyKeywords, label: str) -> Tuple[SSHConnection, str]:
    """Install the application when absent, check it is the tarball under test, and prove Reloader works now.

    The proof is a fresh run of the reload check under its own phase label, so it cannot be a
    result of an earlier case.

    Args:
        request (FixtureRequest): the pytest request.
        safety (ReloaderHostSafetyKeywords): the safety keywords of the case; they record the state to restore.
        label (str): the case label, for example "e"; the phase is "<label>-pre".

    Returns:
        Tuple[SSHConnection, str]: a connection to the active controller and the application version before the event.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    ReloaderLifecycleKeywords(ssh_connection).ensure_installed(safety.run)
    alarm_ids = {alarm[0] for alarm in ReloaderStateKeywords(ssh_connection).get_alarm_keys()}
    if APPLY_IN_PROGRESS_ALARM_ID in alarm_ids:
        ReloaderLifecycleKeywords.fail_blocked("an application apply is in progress (alarm 750.004)")
    active_controller = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    safety.begin_case(active_controller, sorted(set(UNLOCK_ALARM_IDS).intersection(alarm_ids)))

    get_logger().log_test_case_step("Prove Reloader works before the event")
    ReloaderRestartKeywords(ssh_connection).validate_reload_delivers(request, f"{label}-pre")
    return ssh_connection, ApplicationHealthKeywords(ssh_connection).get_app_version(APP_NAME)


def prove_after_event(request: FixtureRequest, label: str, ssh_connection: SSHConnection, host_name: str, boot_count_before: int, version_before: str) -> None:
    """Require one boot, the same application version, ready replicas, and prove Reloader works again.

    Args:
        request (FixtureRequest): the pytest request.
        label (str): the case label; the phase is "<label>-post", a fresh one.
        ssh_connection (SSHConnection): a fresh connection to the active controller.
        host_name (str): the host whose boot is counted.
        boot_count_before (int): the boot count read before the destructive command was sent.
        version_before (str): the application version read before the event.
    """
    events = ReloaderHostEventKeywords(ssh_connection)
    get_logger().log_test_case_step("Require exactly one boot and a ready application")
    events.validate_booted_once(host_name, boot_count_before)
    events.wait_for_reloader_ready()
    validate_equals(ApplicationHealthKeywords(ssh_connection).get_app_version(APP_NAME), version_before, "the application version must not change across the event")
    get_logger().log_test_case_step("Prove Reloader works after the event")
    ReloaderRestartKeywords(ssh_connection).validate_reload_delivers(request, f"{label}-post")


@mark.p2
@mark.lab_has_standby_controller
def test_reloader_reloads_after_standby_lock_unlock_and_reboot(request: FixtureRequest) -> None:
    """Verify Reloader works after a standby controller lock, unlock and graceful reboot (DX).

    Test Steps:
        - Prove Reloader works before the event
        - Lock the standby controller once, unlock it once and wait for the controllers
        - Read its boot count, reboot it gracefully once without waiting, and wait for it to return
        - Require exactly one boot since the reboot (the unlock boot is before the count)
        - Prove Reloader works again

    Args:
        request (FixtureRequest): the pytest request.
    """
    block_unless_authorised([CLASS_LOCK, CLASS_REBOOT])
    safety = start_case(request)
    with safety.guard():
        ssh_connection, version_before = prove_before_event(request, safety, "e")
        hosts = SystemHostListKeywords(ssh_connection)
        standby = hosts.get_standby_controller().get_host_name()

        get_logger().log_test_case_step(f"Lock the standby controller {standby}, then unlock it")
        safety.send_once(f"host-lock:{standby}")
        safety.track_lock(standby, True)
        SystemHostLockKeywords(ssh_connection).lock_host(standby)
        safety.send_once(f"host-unlock:{standby}")
        SystemHostLockKeywords(ssh_connection).unlock_host(standby, exclude_alarm_ids=safety.get_baseline_alarm_ids())
        safety.track_lock(standby, False)
        ReloaderHostEventKeywords(ssh_connection).wait_for_controllers_available()

        get_logger().log_test_case_step(f"Reboot {standby} gracefully once and wait for it to return")
        uptime_before = hosts.get_uptime(standby)
        boot_count_before = ReloaderHostEventKeywords(ssh_connection).get_boot_count(standby)
        safety.send_once(f"reboot:{standby}")
        SystemHostRebootKeywords(LabConnectionKeywords().get_ssh_for_hostname(standby)).host_graceful_reboot_no_wait_non_interactive()
        new_ssh = ReloaderHostEventKeywords.wait_for_host_return(standby, uptime_before, HOST_RETURN_TIMEOUT_SECONDS)

        prove_after_event(request, "e", new_ssh, standby, boot_count_before, version_before)


@mark.p3
@mark.lab_has_standby_controller
def test_reloader_reloads_after_forced_reboot_of_active_controller(request: FixtureRequest) -> None:
    """Verify Reloader works after a forced reboot of the active controller, which swacts (DX).

    Test Steps:
        - Prove Reloader works before the event
        - Read the boot count, force reboot the active controller once without waiting, and wait for it to return
        - Require the other controller to be active and exactly one boot
        - Prove Reloader works again
        - Send one planned swact to restore the original active controller

    Args:
        request (FixtureRequest): the pytest request.
    """
    block_unless_authorised([CLASS_REBOOT, CLASS_SWACT])
    safety = start_case(request)
    with safety.guard():
        ssh_connection, version_before = prove_before_event(request, safety, "f")
        original_active = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()

        get_logger().log_test_case_step(f"Force reboot the active controller {original_active} once and wait for it to return")
        uptime_before = SystemHostListKeywords(ssh_connection).get_uptime(original_active)
        boot_count_before = ReloaderHostEventKeywords(ssh_connection).get_boot_count(original_active)
        safety.send_once(f"reboot-f:{original_active}")
        SystemHostRebootKeywords(LabConnectionKeywords().get_ssh_for_hostname(original_active)).host_force_reboot_no_wait()
        new_ssh = ReloaderHostEventKeywords.wait_for_host_return(original_active, uptime_before, HOST_RETURN_TIMEOUT_SECONDS)
        validate_equals(SystemHostListKeywords(new_ssh).get_active_controller().get_host_name() != original_active, True, "the other controller must be active after the forced reboot")

        prove_after_event(request, "f", new_ssh, original_active, boot_count_before, version_before)

        get_logger().log_test_case_step(f"Restore {original_active} as the active controller with one planned swact")
        safety.send_once(f"swact:{original_active}")
        SystemHostSwactKeywords(new_ssh).ensure_controller_is_active(original_active)


@mark.p2
@mark.lab_is_simplex
def test_reloader_reloads_after_graceful_reboot_simplex(request: FixtureRequest) -> None:
    """Verify Reloader works after a graceful reboot of the only controller (SX).

    The lab is unavailable to everyone for the whole reboot. A hung reboot is not retried: the case
    fails and the lab owner recovers the lab.

    Test Steps:
        - Prove Reloader works before the event
        - Read the boot count, reboot the controller gracefully once without waiting, and wait for it to return
        - Require exactly one boot
        - Prove Reloader works again

    Args:
        request (FixtureRequest): the pytest request.
    """
    block_unless_authorised([CLASS_REBOOT])
    controller_name = SystemHostListKeywords(LabConnectionKeywords().get_active_controller_ssh()).get_active_controller().get_host_name()
    if ReloaderHostEventKeywords.find_bmc_address(controller_name) is None and ReloaderHostSafetyKeywords.find_missing_grants([CLASS_RUNNER_PRESENT]):
        ReloaderLifecycleKeywords.fail_blocked("no reachable BMC in the lab config and no person present; set RELOADER_RUNNER_PRESENT=1 once someone can recover the lab")
    safety = start_case(request)
    with safety.guard():
        ssh_connection, version_before = prove_before_event(request, safety, "g")

        get_logger().log_test_case_step(f"Reboot {controller_name} gracefully once and wait for it to return")
        uptime_before = SystemHostListKeywords(ssh_connection).get_uptime(controller_name)
        boot_count_before = ReloaderHostEventKeywords(ssh_connection).get_boot_count(controller_name)
        safety.send_once(f"reboot:{controller_name}")
        SystemHostRebootKeywords(ssh_connection).host_graceful_reboot_no_wait_non_interactive()
        new_ssh = ReloaderHostEventKeywords.wait_for_host_return(controller_name, uptime_before, HOST_RETURN_TIMEOUT_SECONDS)

        prove_after_event(request, "g", new_ssh, controller_name, boot_count_before, version_before)


@mark.p3
@mark.lab_has_bmc_redfish
def test_reloader_reloads_after_chassis_power_off_and_on(request: FixtureRequest) -> None:
    """Verify Reloader works after a chassis power off and on through the BMC (optional).

    Test Steps:
        - Check the lab config holds a reachable BMC for the host
        - Prove Reloader works before the event
        - Read the boot count, send one ForceOff reset, and wait until the power state reads Off
        - Send one power-on request and wait for the host to return
        - Require exactly one boot
        - Prove Reloader works again

    Args:
        request (FixtureRequest): the pytest request.
    """
    block_unless_authorised([CLASS_BMC_POWER])
    host_list = SystemHostListKeywords(LabConnectionKeywords().get_active_controller_ssh())
    controllers = host_list.get_controllers()
    # On a simplex lab the only controller; on a duplex lab the standby, the least disruptive choice.
    host_name = host_list.get_standby_controller().get_host_name() if len(controllers) > 1 else controllers[0].get_host_name()
    bmc_address = ReloaderHostEventKeywords.find_bmc_address(host_name)
    if bmc_address is None:
        ReloaderLifecycleKeywords.fail_blocked(f"the lab config has no complete and reachable BMC (address, user, password) for {host_name}")
    node = ConfigurationManager.get_lab_config().get_node(host_name)

    def chassis_power() -> RedFishChassisPowerKeywords:
        """Reach the chassis of the host directly from the runner.

        Returns:
            RedFishChassisPowerKeywords: the power keywords of the host.
        """
        return RedFishChassisPowerKeywords(bmc_address, node.get_bm_username(), node.get_bm_password())

    safety = start_case(request, chassis_power)
    with safety.guard():
        ssh_connection, version_before = prove_before_event(request, safety, "h")
        uptime_before = SystemHostListKeywords(ssh_connection).get_uptime(host_name)
        boot_count_before = ReloaderHostEventKeywords(ssh_connection).get_boot_count(host_name)

        get_logger().log_test_case_step(f"Power off the chassis of {host_name} with one ForceOff reset")
        power = chassis_power()
        safety.send_once(f"bmc-force-off:{host_name}")
        safety.track_power(host_name)
        power.power_off_force()
        validate_equals_with_retry(power.get_power_state, "Off", "the power state must read Off before the power-on is sent", timeout=POWER_OFF_TIMEOUT_SECONDS, polling_sleep_time=POWER_POLL_SECONDS)

        get_logger().log_test_case_step(f"Power on the chassis of {host_name} with one request and wait for it to return")
        safety.send_once(f"bmc-power-on:{host_name}")
        power.power_on()
        safety.track_power(None)
        new_ssh = ReloaderHostEventKeywords.wait_for_host_return(host_name, uptime_before, HOST_RETURN_TIMEOUT_SECONDS)

        prove_after_event(request, "h", new_ssh, host_name, boot_count_before, version_before)
