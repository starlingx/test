from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_not_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.fault_management.alarms.objects.alarm_list_object import AlarmListObject
from keywords.cloud_platform.system.service.objects.service_parameter_runtime_location_object import ServiceParameterRuntimeLocationObject
from keywords.cloud_platform.system.service.objects.system_service_parameter_list_output import SystemServiceParameterListOutput
from keywords.cloud_platform.system.service.system_service_parameter_keywords import SystemServiceParameterKeywords
from keywords.linux.grep.grep_keywords import GrepKeywords

CONFIG_OUT_OF_DATE_ALARM_ID = "250.001"


class SystemServiceParameterRuntimeKeywords(BaseKeyword):
    """Keywords to change a service parameter, apply it, and verify it reached the running configuration."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.service_parameter_keywords = SystemServiceParameterKeywords(ssh_connection)

    def get_parameters(self, service: str, section: str) -> SystemServiceParameterListOutput:
        """List the service parameters of one service section.

        Args:
            service (str): Service name, e.g. 'identity'.
            section (str): Section name, e.g. 'config'.

        Returns:
            SystemServiceParameterListOutput: The listed parameters; use its getters to read a parameter or its value.
        """
        return self.service_parameter_keywords.list_service_parameters(service=service, section=section)

    def set_parameter(self, service: str, section: str, name: str, value: str) -> None:
        """Set a service parameter, adding it when it does not exist and modifying it otherwise.

        The change is stored only; use apply_and_wait() to push it to the hosts.

        Args:
            service (str): Service name.
            section (str): Section name.
            name (str): Parameter name.
            value (str): Value to store.
        """
        if self.get_parameters(service, section).has_parameter(name):
            self.service_parameter_keywords.modify_service_parameter(service, section, name, value)
        else:
            self.service_parameter_keywords.add_service_parameter(service, section, name, value)

    def restore_parameter(self, service: str, section: str, name: str, original_value: Optional[str]) -> None:
        """Put a service parameter back to the state it had before a test.

        The parameter is deleted when it did not exist before (original_value is None) and set to
        the original value otherwise. The change is stored only; use apply_and_wait() afterwards if
        the original state must reach the hosts.

        Args:
            service (str): Service name.
            section (str): Section name.
            name (str): Parameter name.
            original_value (Optional[str]): Value before the test, None if the parameter did not exist.
        """
        parameters = self.get_parameters(service, section)
        exists = parameters.has_parameter(name)

        if original_value is None:
            if exists:
                self.service_parameter_keywords.delete_service_parameter(parameters.get_parameter_by_name(name).get_uuid())
            return

        if exists:
            self.service_parameter_keywords.modify_service_parameter(service, section, name, original_value)
        else:
            self.service_parameter_keywords.add_service_parameter(service, section, name, original_value)

    def apply_and_wait(self, service: str, section: str, timeout_in_seconds: int) -> None:
        """Apply the service parameters of a service and wait for the 'configuration out-of-date' alarm (250.001) to clear.

        Args:
            service (str): Service name to apply.
            section (str): Section name to apply, empty string for the whole service.
            timeout_in_seconds (int): Maximum time to wait for alarm 250.001 to clear.

        Raises:
            TimeoutError: If alarm 250.001 is still raised after the timeout.
        """
        self.service_parameter_keywords.apply_service_parameters(service, section)

        alarm = AlarmListObject()
        alarm.set_alarm_id(CONFIG_OUT_OF_DATE_ALARM_ID)
        alarm_list_keywords = AlarmListKeywords(self.ssh_connection)
        alarm_list_keywords.set_timeout_in_seconds(timeout_in_seconds)
        alarm_list_keywords.wait_for_alarms_cleared([alarm])

    def get_runtime_value(self, location: ServiceParameterRuntimeLocationObject) -> Optional[str]:
        """Read the value a service parameter currently has in its configuration file on the host.

        The file is read with sudo because some configuration files are readable by root only.

        Args:
            location (ServiceParameterRuntimeLocationObject): Where the value lands on the host.

        Returns:
            Optional[str]: The value in the file, or None if the line is not present.
        """
        value = GrepKeywords(self.ssh_connection).grep_and_extract_fields(location.get_line_pattern(), location.get_config_file(), field_indices=[location.get_field_index()], use_sudo=True, field_separator=location.get_field_separator())
        return value or None

    def set_apply_and_verify(self, service: str, section: str, name: str, value: str, location: ServiceParameterRuntimeLocationObject, timeout_in_seconds: int) -> None:
        """Set a service parameter, apply it, and verify the value in the service-parameter list and on the host.

        The value on the host is polled because it can lag the clear of alarm 250.001.

        Args:
            service (str): Service name.
            section (str): Section name.
            name (str): Parameter name.
            value (str): Value to set.
            location (ServiceParameterRuntimeLocationObject): Where the value lands on the host.
            timeout_in_seconds (int): Maximum time for the apply and for the value to reach the host.
        """
        self.set_parameter(service, section, name, value)
        self.apply_and_wait(service, section, timeout_in_seconds)
        validate_equals(self.get_parameters(service, section).get_parameter_value(name), value, f"{name} value in the service-parameter list")
        validate_equals_with_retry(lambda: self.get_runtime_value(location), value, f"{name} value in {location.get_config_file()}", timeout=timeout_in_seconds)

    def revert_apply_and_verify(self, service: str, section: str, name: str, original_value: Optional[str], test_value: str, location: ServiceParameterRuntimeLocationObject, timeout_in_seconds: int) -> None:
        """Put a service parameter back to its original state, apply it, and verify the host no longer holds the test value.

        Args:
            service (str): Service name.
            section (str): Section name.
            name (str): Parameter name.
            original_value (Optional[str]): Value before the test, None if the parameter did not exist.
            test_value (str): Value the test set, which must be gone from the host afterwards.
            location (ServiceParameterRuntimeLocationObject): Where the value lands on the host.
            timeout_in_seconds (int): Maximum time for the apply and for the host to drop the test value.
        """
        self.restore_parameter(service, section, name, original_value)
        self.apply_and_wait(service, section, timeout_in_seconds)
        validate_equals(self.get_parameters(service, section).get_parameter_value(name), original_value, f"{name} value in the service-parameter list after the revert")
        validate_not_equals_with_retry(lambda: self.get_runtime_value(location), test_value, f"{name} value in {location.get_config_file()} after the revert", timeout=timeout_in_seconds)

    def restore_and_apply_if_changed(self, service: str, section: str, name: str, original_value: Optional[str], timeout_in_seconds: int) -> None:
        """Restore a service parameter and apply it, only when it differs from its original state.

        Intended for test teardown: it does nothing when the test already reverted the parameter.

        Args:
            service (str): Service name.
            section (str): Section name.
            name (str): Parameter name.
            original_value (Optional[str]): Value before the test, None if the parameter did not exist.
            timeout_in_seconds (int): Maximum time to wait for the apply.
        """
        if self.get_parameters(service, section).get_parameter_value(name) != original_value:
            self.restore_parameter(service, section, name, original_value)
            self.apply_and_wait(service, section, timeout_in_seconds)
