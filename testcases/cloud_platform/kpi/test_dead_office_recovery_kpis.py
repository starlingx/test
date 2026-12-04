"""Dead Office Recovery (DOR) test: power off every host at the BMC, power them back on and check the recovery.

Prerequisites:
    - Lab config (--lab_config_file) with a BMC IP and credentials for every host, reachable from the
      automation runner
    - All hosts unlocked, enabled and available before the test starts

Run with:
    pytest testcases/cloud_platform/kpi/test_dead_office_recovery_kpis.py \
        --lab_config_file=<LAB_CONFIG> -v
"""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager
from keywords.kpi.kpi_recorder_keywords import KpiRecorderKeywords
from keywords.kpi.mtc_agent_dor_log_keywords import MtcAgentDorLogKeywords
from keywords.kpi.multi_host_power_keywords import MultiHostPowerKeywords
from keywords.kpi.running_pod_recovery_keywords import RunningPodRecoveryKeywords
from keywords.system_test.timing_logger import TimingLogger

MULTI_NODE_RECOVERY_ALARM_ID = "700.016"
CONFIG_OUT_OF_DATE_ALARM_ID = "250.001"
# Alarms that SystemHostLockKeywords.is_host_unlocked() treats as "host not ready" (config out-of-date,
# application apply in progress, application reapply needed). Must match the alarm IDs checked there.
HOST_UNLOCK_BLOCKING_ALARM_IDS = [CONFIG_OUT_OF_DATE_ALARM_ID, "750.004", "750.006"]
MULTI_NODE_RECOVERY_CLEAR_TIMEOUT_SECONDS = 1200
MULTI_NODE_RECOVERY_POLL_SECONDS = 60
# A host that is still not available (for example still degraded) after this time fails the test.
HOST_AVAILABLE_TIMEOUT_SECONDS = 1800
ALARMS_CLEAR_TIMEOUT_SECONDS = 1200
ALARMS_CHECK_INTERVAL_SECONDS = 15
POD_RESTORE_TIMEOUT_SECONDS = 3600
# 250.001 must clear by itself within this time; it is not cleared by a lock/unlock.
CONFIG_OUT_OF_DATE_CLEAR_TIMEOUT_SECONDS = 600


@mark.p0
def test_dead_office_recovery_kpis(request: FixtureRequest):
    """Verify the system recovers after all hosts lose power at the same time.

    Powers off every host at the BMC, powers them back on and checks that all hosts become unlocked,
    enabled and available, that alarms clear, that every host logged a DOR record in mtcAgent.log without a
    double reboot, and that the Running pods are restored. Records the DOR recovery times as KPIs.
    Does not cover stx-openstack VMs and does not capture the console.

    Preconditions:
        - Every host has a BMC reachable from the automation runner
        - All hosts are unlocked, enabled and available

    Setup:
        - Collect hosts, the existing alarms and the Running pod baseline
        - Verify the BMC of every host is reachable
        - Register a finalizer that powers on any host left off

    Test Steps:
        1. Power off all hosts
        2. Power on all hosts
        3. Wait up to 1800 s for all hosts to be unlocked, enabled and available (a host left degraded fails)
        4. Wait for the multi-node recovery alarm to clear
        5. Wait up to 600 s for alarm 250.001 (config out-of-date) to clear
        6. Wait for all new alarms to clear
        7. SSH to every host
        8. Read the DOR records from mtcAgent.log
        9. Verify alarm 250.001 was not raised again
        10. Record the KPIs (CSV and KPI database)
        11. Verify no host rebooted twice (FAILED)
        12. Wait for the Running pods to be restored
        13. Log the recovery summary

    Teardown:
        - Power on any host whose chassis is not on
    """
    get_logger().log_setup_step("Collect hosts, existing alarms and the Running pod baseline")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    host_output = SystemHostListKeywords(ssh_connection).get_system_host_list()
    host_names = host_output.get_host_names()
    controller_names = host_output.get_controller_names()
    # get_computer_names() and get_storages() raise when the lab has no host of that personality (e.g. AIO labs),
    # so they are only called when the lab has one. Otherwise the list stays empty and no such KPI is recorded.
    personalities = {host.get_personality() for host in host_output.get_hosts()}
    worker_names = host_output.get_computer_names() if "worker" in personalities else []
    storage_names = [host.get_host_name() for host in host_output.get_storages()] if "storage" in personalities else []
    get_logger().log_info(f"Hosts: {host_names}")

    alarm_keywords = AlarmListKeywords(ssh_connection)
    alarm_keywords.set_timeout_in_seconds(ALARMS_CLEAR_TIMEOUT_SECONDS)
    alarm_keywords.set_check_interval_in_seconds(ALARMS_CHECK_INTERVAL_SECONDS)
    pre_existing_alarms = alarm_keywords.alarm_list()
    get_logger().log_info(f"Alarms before power-off: {[str(alarm) for alarm in pre_existing_alarms]}")
    # Alarms that were already active before the power-off are ignored afterwards:
    # matched by alarm ID and entity ID, whatever their severity.
    host_unlock_excluded_alarm_ids = alarm_keywords.get_alarm_ids_present(pre_existing_alarms, HOST_UNLOCK_BLOCKING_ALARM_IDS)
    alarms_to_ignore = alarm_keywords.get_alarms_with_all_severities(pre_existing_alarms)

    pod_keywords = RunningPodRecoveryKeywords(ssh_connection)
    baseline_pods = pod_keywords.get_running_pod_snapshot()
    get_logger().log_info(f"Running pods before power-off: {baseline_pods.get_running_count()}")

    get_logger().log_setup_step("Verify the BMC of every host is reachable")
    power_keywords = MultiHostPowerKeywords(ssh_connection)
    power_keywords.validate_bmc_reachable(host_names)

    def teardown_power_on():
        get_logger().log_teardown_step("Power on any host whose chassis is not on")
        power_keywords.power_on_hosts_left_off(host_names)

    request.addfinalizer(teardown_power_on)

    get_logger().log_test_case_step("Power off all hosts")
    power_off_time = power_keywords.power_off_all_hosts(host_names)
    get_logger().log_info(f"Power-off time on the controller clock: {power_off_time}")

    get_logger().log_test_case_step("Power on all hosts")
    power_keywords.power_on_all_hosts(host_names)

    get_logger().log_test_case_step("Wait for all hosts to be unlocked, enabled and available")
    lock_keywords = SystemHostLockKeywords(ssh_connection)
    host_wait_excluded_alarm_ids = host_unlock_excluded_alarm_ids + [CONFIG_OUT_OF_DATE_ALARM_ID]
    for host_name in host_names:
        validate_equals(
            lock_keywords.wait_for_host_unlocked(host_name, unlock_wait_timeout=HOST_AVAILABLE_TIMEOUT_SECONDS, exclude_alarm_ids=host_wait_excluded_alarm_ids),
            True,
            f"Host {host_name} is unlocked, enabled and available after the power outage",
        )

    # The session opened before the power-off died with the controllers, and the active controller may have
    # changed, so use a new connection to the active controller for the rest of the test.
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    alarm_keywords = AlarmListKeywords(ssh_connection)
    alarm_keywords.set_timeout_in_seconds(ALARMS_CLEAR_TIMEOUT_SECONDS)
    alarm_keywords.set_check_interval_in_seconds(ALARMS_CHECK_INTERVAL_SECONDS)
    pod_keywords = RunningPodRecoveryKeywords(ssh_connection)

    get_logger().log_test_case_step(f"Wait for alarm {MULTI_NODE_RECOVERY_ALARM_ID} to clear")
    validate_equals_with_retry(
        lambda: alarm_keywords.is_alarm_present(MULTI_NODE_RECOVERY_ALARM_ID),
        False,
        f"Alarm {MULTI_NODE_RECOVERY_ALARM_ID} cleared",
        timeout=MULTI_NODE_RECOVERY_CLEAR_TIMEOUT_SECONDS,
        polling_sleep_time=MULTI_NODE_RECOVERY_POLL_SECONDS,
    )

    get_logger().log_test_case_step(f"Wait for alarm {CONFIG_OUT_OF_DATE_ALARM_ID} (config out-of-date) to clear by itself")
    validate_equals_with_retry(
        lambda: alarm_keywords.is_alarm_present(CONFIG_OUT_OF_DATE_ALARM_ID),
        False,
        f"Alarm {CONFIG_OUT_OF_DATE_ALARM_ID} cleared",
        timeout=CONFIG_OUT_OF_DATE_CLEAR_TIMEOUT_SECONDS,
        polling_sleep_time=ALARMS_CHECK_INTERVAL_SECONDS,
    )

    get_logger().log_test_case_step("Wait for all new alarms to clear")
    alarm_keywords.wait_for_all_alarms_cleared_excluding(
        excluded_alarms=alarms_to_ignore,
        tolerate_query_failure=True,
    )

    get_logger().log_test_case_step("SSH to every host")
    for host_name in host_names:
        LabConnectionKeywords().get_ssh_for_hostname(host_name)
        get_logger().log_info(f"SSH to {host_name} was successful")

    get_logger().log_test_case_step("Read the DOR records from mtcAgent.log")
    recovery = MtcAgentDorLogKeywords(ssh_connection).get_dor_recovery(host_names, power_off_time)
    validate_equals(recovery.get_host_names_missing_dor_record(), [], "Hosts with no DOR record in mtcAgent.log after the power-off")
    validate_equals(recovery.get_host_names_missing_available_record(), [], "Hosts with no available line in mtcAgent.log after the power-off")

    # After DOR, 250.001 was seen to clear and then be raised again (sometimes on another host) after the
    # "all new alarms cleared" wait had passed, so check it once more instead of trying to recover the hosts.
    get_logger().log_test_case_step(f"Verify alarm {CONFIG_OUT_OF_DATE_ALARM_ID} was not raised again")
    validate_equals(alarm_keywords.is_alarm_present(CONFIG_OUT_OF_DATE_ALARM_ID), False, f"Alarm {CONFIG_OUT_OF_DATE_ALARM_ID} (config out-of-date) is not active after the recovery")

    get_logger().log_test_case_step("Record the KPIs")
    timing_logger = TimingLogger("dead_office_recovery", column_headers=recovery.get_kpi_headers(controller_names, worker_names, storage_names))
    timing_logger.log_timings(*recovery.get_kpi_values(controller_names, worker_names, storage_names))
    kpi_measure_details = {
        "lab_name": ConfigurationManager.get_lab_config().get_lab_name(),
        "software_version": CloudPlatformVersionManager.get_sw_version().get_name(),
    }
    KpiRecorderKeywords().record_kpi_measures(recovery.get_kpi_measures(controller_names, worker_names, storage_names, kpi_measure_details))

    get_logger().log_test_case_step("Verify no host rebooted twice")
    validate_equals(recovery.get_host_names_with_failed_record(), [], "Hosts that reported FAILED in their DOR record (double reboot)")

    get_logger().log_test_case_step("Wait for the Running pods to be restored")
    recovered_pods = pod_keywords.wait_for_running_pods_restored_and_log_differences(baseline_pods, timeout=POD_RESTORE_TIMEOUT_SECONDS)
    # Intentionally only the total is checked: pods of a respun workload change owner prefix or count, so the
    # per-owner differences are logged by the keyword for information but do not fail the test.
    validate_equals(
        recovered_pods.get_running_count() >= baseline_pods.get_running_count(),
        True,
        f"Running pods after recovery ({recovered_pods.get_running_count()}) are at least the baseline ({baseline_pods.get_running_count()})",
    )

    get_logger().log_test_case_step("Log the recovery summary")
    final_hosts = SystemHostListKeywords(ssh_connection).get_system_host_list().get_hosts()
    host_availability = {host.get_host_name(): host.get_availability() for host in final_hosts}
    get_logger().log_info("Dead office recovery summary\n" + recovery.get_summary_table(host_availability))
