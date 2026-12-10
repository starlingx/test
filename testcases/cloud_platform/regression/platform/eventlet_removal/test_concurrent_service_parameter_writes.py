"""Eventlet removal: concurrent write isolation tests."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.service.concurrent_service_parameter_keywords import ConcurrentServiceParameterKeywords
from keywords.cloud_platform.system.service.objects.system_service_parameter_object import SystemServiceParameterObject
from keywords.cloud_platform.system.service.system_service_parameter_runtime_keywords import SystemServiceParameterRuntimeKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords

ALARM_DWELL_SECONDS = 60


@mark.p1
def test_concurrent_service_parameter_writes_do_not_cross_contaminate(request: FixtureRequest):
    """Concurrent service-parameter writes each keep their own value.

    Modifies four service parameters of different services at the same time, each to its own
    distinct value, and checks every parameter holds exactly its own value afterwards. A value
    landing on the wrong parameter or a transaction error indicates the DB session is shared
    between concurrent requests. The test values are never applied to the hosts. Any service
    parameter change raises alarm 250.001 on the hosts, so teardown restores the original
    values and applies the touched services to clear it.

    Preconditions:
        - System is healthy and no alarms are raised

    Setup:
        - Record the original value of each parameter and seed each parameter with a starting value
        - Open one SSH connection per parameter

    Test Steps:
        1. Modify all parameters at the same time, each to its own target value
        2. Verify each parameter holds its own target value

    Teardown:
        - Restore every parameter to its original state
        - Apply the touched services and wait for alarm 250.001 to clear
        - Wait for the Kubernetes API to answer and for all alarms to clear
    """
    # (service, section, name, seed value, target value). Seed and target differ so each write is a real change.
    parameter_table = [
        ("identity", "config", "token_expiration", "3600", "7200"),
        ("platform", "maintenance", "heartbeat_period", "1000", "900"),
        ("kubernetes", "kubelet", "nodeStatusUpdateFrequency", "10s", "4s"),
        ("platform", "config", "cpu_max_freq_min_percentage", "70", "80"),
    ]

    apply_timeout_in_seconds = 900

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    parameter_keywords = SystemServiceParameterRuntimeKeywords(ssh_connection)

    get_logger().log_setup_step("Recording the original value of each parameter")
    original_values = {}
    for service, section, name, _seed_value, _target_value in parameter_table:
        original_values[(service, section, name)] = parameter_keywords.get_parameters(service, section).get_parameter_value(name)

    def restore_parameters() -> None:
        """Restore every parameter to its original state, then apply the touched services to clear alarm 250.001."""
        get_logger().log_teardown_step("Restore the service parameters to their original values")
        for (service, section, name), original_value in original_values.items():
            parameter_keywords.restore_parameter(service, section, name, original_value)
        for service in sorted({service for service, _section, _name, _seed_value, _target_value in parameter_table}):
            parameter_keywords.apply_and_wait(service, "", apply_timeout_in_seconds)
        # Applying the kubernetes service briefly takes the Kubernetes control plane down.
        KubectlGetPodsKeywords(ssh_connection).wait_for_kubernetes_api_available(apply_timeout_in_seconds)
        # fm-api can refuse connections for a while after the platform apply, so a failed alarm query is retried.
        AlarmListKeywords(ssh_connection).wait_for_all_alarms_cleared_excluding(tolerate_query_failure=True, dwell_seconds=ALARM_DWELL_SECONDS)

    request.addfinalizer(restore_parameters)

    get_logger().log_setup_step("Seeding each parameter with its starting value")
    for service, section, name, seed_value, _target_value in parameter_table:
        parameter_keywords.set_parameter(service, section, name, seed_value)

    get_logger().log_setup_step("Opening one SSH connection per parameter")
    ssh_connections = [LabConnectionKeywords().get_active_controller_ssh() for _ in parameter_table]

    get_logger().log_test_case_step("Modifying all parameters at the same time, each to its own target value")
    parameters_to_modify = [SystemServiceParameterObject(service=service, section=section, name=name, value=target_value) for service, section, name, _seed_value, target_value in parameter_table]
    ConcurrentServiceParameterKeywords().modify_parameters_concurrently(ssh_connections, parameters_to_modify)

    get_logger().log_test_case_step("Verifying each parameter holds its own target value")
    for service, section, name, _seed_value, target_value in parameter_table:
        observed_value = parameter_keywords.get_parameters(service, section).get_parameter_value(name)
        validate_equals(observed_value, target_value, f"Value of {service}/{section}/{name} after the concurrent writes")
