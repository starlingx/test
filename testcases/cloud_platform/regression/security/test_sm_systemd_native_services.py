from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.cloud_platform.sm.object.sm_plugin_type_enum import SMPluginType
from keywords.cloud_platform.sm.object.sm_security_service_enum import SMSecurityService
from keywords.cloud_platform.sm.sm_alarm_keywords import SMAlarmKeywords
from keywords.cloud_platform.sm.sm_db_keywords import SMDbKeywords
from keywords.cloud_platform.sm.sm_keywords import SMKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p0
def test_sm_db_rows_use_sysd_service_plugin():
    """Verify the SM database rows of the converted services use the sysd-service plugin.

    Preconditions:
        - System is installed with a build that converts at least one in-scope service

    Setup:
        - None

    Test Steps:
        1. Verify every in-scope service is listed in sm-dump
        2. In the runtime SM database, verify each converted service has only sysd-service rows with a systemd
           unit name and the start, stop and status commands, and services not yet converted still use ocf-script or lsb-script
        3. Verify the same in the persistent SM database

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    in_scope_services = SMSecurityService.get_service_names()
    always_listed_services = [service_name for service_name in in_scope_services if service_name != SMSecurityService.IPSEC_CONFIG.value]
    systemd_plugin_type = SMPluginType.SYSTEMD_SERVICE.value
    legacy_plugin_types = [SMPluginType.OCF_SCRIPT.value, SMPluginType.LSB_SCRIPT.value]
    expected_command_by_action = {"enable": "start", "disable": "stop", "audit-enabled": "status", "audit-disabled": "status"}

    get_logger().log_test_case_step("Verify every in-scope service is listed in sm-dump")
    sm_dump_output = SMKeywords(ssh_connection).get_sm_dump()
    validate_equals(sm_dump_output.get_service_names_not_listed(always_listed_services), [], "Services missing from sm-dump")

    sm_db_keywords = SMDbKeywords(ssh_connection)
    get_logger().log_test_case_step("Verify the plugin rows of the runtime SM database")
    runtime_output = sm_db_keywords.get_service_actions(in_scope_services, SMDbKeywords.RUNTIME_DATABASE_PATH)
    validate_greater_than(len(runtime_output.get_service_names_with_plugin_type(systemd_plugin_type)), 0, f"Services that use {systemd_plugin_type} in the runtime SM database")
    validate_equals(runtime_output.get_plugin_differences(systemd_plugin_type, expected_command_by_action, legacy_plugin_types), [], "Runtime SM database rows that differ from the plugin rules")

    get_logger().log_test_case_step("Verify the plugin rows of the persistent SM database")
    persistent_output = sm_db_keywords.get_service_actions(in_scope_services, sm_db_keywords.get_persistent_database_path())
    validate_greater_than(len(persistent_output.get_service_names_with_plugin_type(systemd_plugin_type)), 0, f"Services that use {systemd_plugin_type} in the persistent SM database")
    validate_equals(persistent_output.get_plugin_differences(systemd_plugin_type, expected_command_by_action, legacy_plugin_types), [], "Persistent SM database rows that differ from the plugin rules")


@mark.p0
def test_sm_services_are_provisioned_and_enabled_active_on_the_active_controller():
    """Verify the in-scope services are provisioned and enabled-active on the active controller.

    Preconditions:
        - None

    Setup:
        - None

    Test Steps:
        1. Verify every in-scope service is provisioned (ipsec-config only when IPsec is enabled)
        2. Verify sm-dump lists the provisioned services and no others
        3. Verify the provisioned services are enabled-active
        4. Verify no service management alarm is raised

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    sm_db_keywords = SMDbKeywords(ssh_connection)
    service_names = SMSecurityService.get_service_names()
    provisioned_only_with_ipsec = [SMSecurityService.IPSEC_CONFIG.value]
    enabled_active = ("enabled-active", "enabled-active")

    get_logger().log_test_case_step("Verify every in-scope service is provisioned")
    validate_equals(sm_db_keywords.get_service_names_not_provisioned(service_names, provisioned_only_with_ipsec), [], "In-scope services that are not provisioned")

    get_logger().log_test_case_step("Verify sm-dump lists the provisioned services and no others")
    provisioned_service_names = sm_db_keywords.get_provisioned_service_names(service_names)
    sm_dump_output = SMKeywords(ssh_connection).get_sm_dump()
    validate_equals(sorted(sm_dump_output.get_listed_service_names(service_names)), sorted(provisioned_service_names), "Services listed in sm-dump compared with the provisioned services")

    get_logger().log_test_case_step("Verify the provisioned services are enabled-active")
    expected_states = {service_name: enabled_active for service_name in provisioned_service_names}
    validate_equals(sm_dump_output.get_state_differences(expected_states), [], "Services that are not enabled-active")

    get_logger().log_test_case_step("Verify no service management alarm is raised")
    validate_equals(SMAlarmKeywords(ssh_connection).get_service_management_alarm_ids(), [], "Service management alarms (400.xxx)")


@mark.p3
def test_sm_management_ip_waits_for_open_ldap():
    """Verify the management IP services are enabled only after open-ldap is enabled-active.

    Preconditions:
        - None

    Setup:
        - None

    Test Steps:
        1. Read the SM dependency rows in which open-ldap is the dependent
        2. Verify management-ipv4 and management-ipv6 have an enable dependency on open-ldap in state enabled-active

    Teardown:
        - None
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    open_ldap = SMSecurityService.OPEN_LDAP.value
    expected_rows = [["management-ipv4", "enable", open_ldap, "enabled-active"], ["management-ipv6", "enable", open_ldap, "enabled-active"]]

    get_logger().log_test_case_step("Read the SM dependency rows in which open-ldap is the dependent")
    rows = SMDbKeywords(ssh_connection).get_dependency_rows_of_dependent(open_ldap)

    get_logger().log_test_case_step("Verify the management IP services wait for open-ldap")
    validate_equals(rows, expected_rows, "SM dependency rows on open-ldap")
