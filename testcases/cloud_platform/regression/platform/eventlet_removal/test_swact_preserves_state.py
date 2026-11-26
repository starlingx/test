"""Eventlet removal: lifecycle tests around controller swact."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_greater_than
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.system.service.system_service_parameter_keywords import SystemServiceParameterKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.drbd.drbd_keywords import DrbdKeywords

SYSINV_LOG = "/var/log/sysinv.log"
FM_API_LOG = "/var/log/fm-api.log"
TRACEBACK_PATTERN = "Traceback"
DRBD_RESYNC_TIMEOUT_SECONDS = 600


@mark.p0
@mark.lab_has_standby_controller
def test_swact_preserves_service_and_state(request: FixtureRequest):
    """Swact preserves sysinv/fm service and platform state.

    Swacts the active controller and checks that the new active controller serves the same
    platform state as before, DRBD re-establishes, and sysinv/fm logged no new tracebacks.
    Not run on simplex (no peer controller).

    Preconditions:
        - Duplex or standard lab with both controllers unlocked, enabled and available
        - No alarms raised
        - DRBD connected and UpToDate

    Setup:
        - Record the service-parameter list, the controller roles and the sysinv/fm log positions on the standby controller

    Test Steps:
        1. Verify the lab is healthy and DRBD is connected and UpToDate
        2. Swact the active controller
        3. Verify the previous standby controller is now active
        4. Verify the service-parameter list is unchanged on the new active controller
        5. Verify DRBD is connected and UpToDate again
        6. Verify no tracebacks were logged by sysinv and fm during the swact

    Teardown:
        - Verify all hosts are healthy and no alarms remain
    """
    active_ssh = LabConnectionKeywords().get_active_controller_ssh()

    def verify_lab_is_healthy() -> None:
        """Verify hosts are healthy and no alarms remain, using a fresh connection to the current active controller."""
        get_logger().log_teardown_step("Verify all hosts are healthy and no alarms remain")
        health_keywords = HealthKeywords(LabConnectionKeywords().get_active_controller_ssh())
        health_keywords.validate_hosts_health()
        health_keywords.validate_no_alarms()

    request.addfinalizer(verify_lab_is_healthy)

    get_logger().log_setup_step("Recording controller roles, service-parameter list and log positions")
    host_list_keywords = SystemHostListKeywords(active_ssh)
    previous_active_name = host_list_keywords.get_active_controller().get_host_name()
    previous_standby_name = host_list_keywords.get_standby_controller().get_host_name()
    parameters_before = sorted(str(parameter) for parameter in SystemServiceParameterKeywords(active_ssh).list_service_parameters().get_parameters())

    # The standby controller becomes the active one, so its logs are the ones that must stay free of tracebacks.
    standby_file_keywords = FileKeywords(LabConnectionKeywords().get_standby_controller_ssh())
    sysinv_log_start_line = standby_file_keywords.get_file_line_count(SYSINV_LOG)
    fm_api_log_start_line = standby_file_keywords.get_file_line_count(FM_API_LOG)
    # A log that cannot be read returns 0 lines and would make the traceback scan pass trivially.
    validate_greater_than(sysinv_log_start_line, 0, f"{SYSINV_LOG} is readable and not empty on {previous_standby_name}")

    get_logger().log_test_case_step("Verifying the lab is healthy and DRBD is connected and UpToDate")
    verify_lab_is_healthy()
    validate_equals(DrbdKeywords(active_ssh).is_connected_and_uptodate(), True, "DRBD is connected and UpToDate before the swact")

    get_logger().log_test_case_step(f"Swacting the active controller {previous_active_name}")
    swact_keywords = SystemHostSwactKeywords(active_ssh)
    swact_keywords.host_swact()
    swact_keywords.wait_for_services_settled()

    get_logger().log_test_case_step("Verifying the previous standby controller is now active")
    new_active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    new_active_name = SystemHostListKeywords(new_active_ssh).get_active_controller().get_host_name()
    validate_equals(new_active_name, previous_standby_name, "Active controller after the swact")

    get_logger().log_test_case_step("Verifying the service-parameter list is unchanged on the new active controller")
    parameters_after = sorted(str(parameter) for parameter in SystemServiceParameterKeywords(new_active_ssh).list_service_parameters().get_parameters())
    validate_equals(parameters_after, parameters_before, "Service-parameter list after the swact")

    get_logger().log_test_case_step("Verifying DRBD is connected and UpToDate again")
    new_drbd_keywords = DrbdKeywords(new_active_ssh)
    validate_equals_with_retry(new_drbd_keywords.is_connected_and_uptodate, True, "DRBD is connected and UpToDate after the swact", timeout=DRBD_RESYNC_TIMEOUT_SECONDS, polling_sleep_time=15)

    get_logger().log_test_case_step("Verifying no tracebacks were logged by sysinv and fm during the swact")
    new_active_file_keywords = FileKeywords(new_active_ssh)
    sysinv_tracebacks = new_active_file_keywords.read_file_from_line(SYSINV_LOG, sysinv_log_start_line, TRACEBACK_PATTERN)
    fm_api_tracebacks = new_active_file_keywords.read_file_from_line(FM_API_LOG, fm_api_log_start_line, TRACEBACK_PATTERN)
    validate_equals(len(sysinv_tracebacks), 0, f"Tracebacks in {SYSINV_LOG} since the swact: {sysinv_tracebacks}")
    validate_equals(len(fm_api_tracebacks), 0, f"Tracebacks in {FM_API_LOG} since the swact: {fm_api_tracebacks}")
