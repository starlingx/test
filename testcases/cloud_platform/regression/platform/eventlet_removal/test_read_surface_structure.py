"""Eventlet removal: API read-surface equivalence tests."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than, validate_list_contains, validate_not_none
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.controllerfs.system_controllerfs_keywords import SystemControllerFSKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.kubernetes.kubernetes_version_list_keywords import SystemKubernetesListKeywords
from keywords.cloud_platform.system.network.system_network_keywords import SystemNetworkKeywords
from keywords.cloud_platform.system.service.system_service_keywords import SystemServiceKeywords
from keywords.cloud_platform.system.service.system_service_parameter_keywords import SystemServiceParameterKeywords
from keywords.cloud_platform.system.storage.system_storage_backend_keywords import SystemStorageBackendKeywords


@mark.p1
def test_read_surface_structure_and_self_consistency():
    """The sysinv and fm read surface answers with well-formed, self-consistent data.

    Runs the read commands of sysinv and fm and checks each answers and parses, the values are in
    their valid sets, and host-show agrees with host-list for every host. The check needs no
    eventlet baseline. The concurrent self-check is covered by test_concurrent_host_show_asked_equals_returned,
    and a diff against a saved eventlet baseline is not part of this test.

    Preconditions:
        - System is healthy and the active controller is reachable over SSH

    Setup:
        None

    Test Steps:
        1. Read the host list and verify every host has valid administrative and operational states
        2. Verify host-show for each host agrees with the host list
        3. Read service-parameter, controllerfs, service, application, storage-backend, network and kube-version lists and verify each answers
        4. Verify the lists that are always populated are not empty and a Kubernetes version is active
        5. Read the alarm list and verify it answers

    Teardown:
        None
    """
    valid_administrative_states = ["locked", "unlocked"]
    valid_operational_states = ["enabled", "disabled"]

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Reading the host list and verifying the host states")
    hosts = SystemHostListKeywords(ssh_connection).get_system_host_list().get_hosts()
    validate_greater_than(len(hosts), 0, "Number of hosts in the host list")
    for host in hosts:
        validate_list_contains(host.get_administrative(), valid_administrative_states, f"Administrative state of {host.get_host_name()}")
        validate_list_contains(host.get_operational(), valid_operational_states, f"Operational state of {host.get_host_name()}")
        validate_not_none(host.get_availability(), f"Availability of {host.get_host_name()}")

    get_logger().log_test_case_step("Verifying host-show agrees with the host list for each host")
    host_show_keywords = SystemHostShowKeywords(ssh_connection)
    for host in hosts:
        host_show = host_show_keywords.get_system_host_show_output(host.get_host_name()).get_system_host_show_object()
        validate_equals(host_show.get_hostname(), host.get_host_name(), f"Hostname returned by host-show for {host.get_host_name()}")
        validate_equals(host_show.get_administrative(), host.get_administrative(), f"Administrative state of {host.get_host_name()} in host-show vs host-list")
        validate_equals(host_show.get_operational(), host.get_operational(), f"Operational state of {host.get_host_name()} in host-show vs host-list")

    get_logger().log_test_case_step("Reading the remaining sysinv lists")
    service_parameters = SystemServiceParameterKeywords(ssh_connection).list_service_parameters().get_parameters()
    controller_filesystems = SystemControllerFSKeywords(ssh_connection).get_system_controllerfs_list().get_filesystems()
    SystemServiceKeywords(ssh_connection).get_system_service_list()
    applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list().get_applications()
    SystemStorageBackendKeywords(ssh_connection).get_system_storage_backend_list()
    networks = SystemNetworkKeywords(ssh_connection).get_system_network_list().get_system_network()
    kube_versions = SystemKubernetesListKeywords(ssh_connection).get_system_kube_version_list().get_kubernetes_version()

    get_logger().log_test_case_step("Verifying the always-populated lists are not empty and a Kubernetes version is active")
    validate_greater_than(len(service_parameters), 0, "Number of service parameters")
    validate_greater_than(len(controller_filesystems), 0, "Number of controller filesystems")
    validate_greater_than(len(networks), 0, "Number of networks")
    validate_greater_than(len(kube_versions), 0, "Number of Kubernetes versions")
    validate_not_none(SystemKubernetesListKeywords(ssh_connection).get_system_kube_version_list().get_active_kubernetes_version(), "Active Kubernetes version")
    for application in applications:
        validate_not_none(application.get_status(), f"Status of application {application.get_application()}")

    get_logger().log_test_case_step("Reading the alarm list")
    alarms = AlarmListKeywords(ssh_connection).get_alarm_list().get_alarms()
    validate_not_none(alarms, "Alarm list")
