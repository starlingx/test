"""Eventlet removal: service-parameter modify + apply write-path tests."""

from typing import Optional

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.service.objects.service_parameter_runtime_location_object import ServiceParameterRuntimeLocationObject
from keywords.cloud_platform.system.service.system_service_parameter_runtime_keywords import SystemServiceParameterRuntimeKeywords

# keystone.conf holds "expiration=3600" (older builds "expiration = 3600"), so the value is the second "=" field.
KEYSTONE_EXPIRATION_LOCATION = ServiceParameterRuntimeLocationObject("/etc/keystone/keystone.conf", "^expiration *=", "=", 2)

# kubelet config.yaml holds "nodeStatusUpdateFrequency: 4s", so the value is the second ":" field.
KUBELET_NODE_STATUS_LOCATION = ServiceParameterRuntimeLocationObject("/var/lib/kubelet/config.yaml", "^nodeStatusUpdateFrequency:", ":", 2)

# Time the alarm list must stay clear after an apply.
ALARM_DWELL_SECONDS = 60


@mark.p1
def test_identity_service_parameter_modify_apply_round_trip(request: FixtureRequest):
    """A short service-parameter change (identity token_expiration) reaches the running configuration.

    Changes identity/config token_expiration, applies it, and verifies the new value both in the
    service-parameter list and in the keystone configuration on the host, then reverts and verifies
    the runtime value is no longer the test value. Exercises the sysinv nested-write and apply chain.

    Preconditions:
        - System is healthy and no alarms are raised

    Setup:
        - Record the current value of the parameter (or that it is not set)

    Test Steps:
        1. Set the parameter to a value different from the current one, apply it, and verify the new value in the service-parameter list and in the keystone configuration on the host
        2. Revert the parameter, apply it, and verify the keystone configuration on the host no longer holds the test value
        3. Verify no alarms remain

    Teardown:
        - Restore the original parameter state and apply if it still differs
    """
    service = "identity"
    section = "config"
    name = "token_expiration"
    apply_timeout_in_seconds = 300

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    parameter_keywords = SystemServiceParameterRuntimeKeywords(ssh_connection)

    get_logger().log_setup_step(f"Recording the current value of {service}/{section}/{name}")
    original_value: Optional[str] = parameter_keywords.get_parameters(service, section).get_parameter_value(name)
    test_value = "3600" if original_value == "7200" else "7200"

    def restore_parameter() -> None:
        """Put the parameter back to its original state and apply it when it differs."""
        get_logger().log_teardown_step("Restore the service parameter to its original state")
        parameter_keywords.restore_and_apply_if_changed(service, section, name, original_value, apply_timeout_in_seconds)

    request.addfinalizer(restore_parameter)

    get_logger().log_test_case_step(f"Setting {name} to {test_value}, applying, and verifying it on the host")
    parameter_keywords.set_apply_and_verify(service, section, name, test_value, KEYSTONE_EXPIRATION_LOCATION, apply_timeout_in_seconds)

    get_logger().log_test_case_step("Reverting the parameter, applying, and verifying the host no longer holds the test value")
    parameter_keywords.revert_apply_and_verify(service, section, name, original_value, test_value, KEYSTONE_EXPIRATION_LOCATION, apply_timeout_in_seconds)

    get_logger().log_test_case_step("Verifying no alarms remain")
    # fm-api can refuse connections for a while after the apply, so a failed alarm query is retried.
    AlarmListKeywords(ssh_connection).wait_for_all_alarms_cleared_excluding(tolerate_query_failure=True, dwell_seconds=ALARM_DWELL_SECONDS)


@mark.p1
def test_kubelet_service_parameter_modify_apply_round_trip(request: FixtureRequest):
    """A deep service-parameter change (kubelet nodeStatusUpdateFrequency) reaches the running configuration.

    Changes kubernetes/kubelet nodeStatusUpdateFrequency, applies it, and verifies the new value both
    in the service-parameter list and in the kubelet configuration on the host, then reverts and
    verifies the runtime value is no longer the test value. The value is rendered to host
    configuration through puppet, so this covers the longest apply chain.

    Preconditions:
        - System is healthy and no alarms are raised

    Setup:
        - Record the current value of the parameter (or that it is not set)

    Test Steps:
        1. Set the parameter to a value different from the current one, apply it, and verify the new value in the service-parameter list and in the kubelet configuration on the host
        2. Revert the parameter, apply it, and verify the kubelet configuration on the host no longer holds the test value
        3. Verify no alarms remain

    Teardown:
        - Restore the original parameter state and apply if it still differs
    """
    service = "kubernetes"
    section = "kubelet"
    name = "nodeStatusUpdateFrequency"
    apply_timeout_in_seconds = 900

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    parameter_keywords = SystemServiceParameterRuntimeKeywords(ssh_connection)

    get_logger().log_setup_step(f"Recording the current value of {service}/{section}/{name}")
    original_value: Optional[str] = parameter_keywords.get_parameters(service, section).get_parameter_value(name)
    test_value = "5s" if original_value == "4s" else "4s"

    def restore_parameter() -> None:
        """Put the parameter back to its original state and apply it when it differs."""
        get_logger().log_teardown_step("Restore the service parameter to its original state")
        parameter_keywords.restore_and_apply_if_changed(service, section, name, original_value, apply_timeout_in_seconds)

    request.addfinalizer(restore_parameter)

    get_logger().log_test_case_step(f"Setting {name} to {test_value}, applying, and verifying it on the host")
    parameter_keywords.set_apply_and_verify(service, section, name, test_value, KUBELET_NODE_STATUS_LOCATION, apply_timeout_in_seconds)

    get_logger().log_test_case_step("Reverting the parameter, applying, and verifying the host no longer holds the test value")
    parameter_keywords.revert_apply_and_verify(service, section, name, original_value, test_value, KUBELET_NODE_STATUS_LOCATION, apply_timeout_in_seconds)

    get_logger().log_test_case_step("Verifying no alarms remain")
    # fm-api can refuse connections for a while after the apply, so a failed alarm query is retried.
    AlarmListKeywords(ssh_connection).wait_for_all_alarms_cleared_excluding(tolerate_query_failure=True, dwell_seconds=ALARM_DWELL_SECONDS)
