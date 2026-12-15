from typing import Union

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.sm.object.sm_service_action_object import SMServiceActionObject


class SMServiceActionOutput:
    """Parses the pipe separated output of a SERVICE_ACTIONS query on the SM database.

    The output of a command run with send_as_sudo ends with the shell prompt line, which is skipped.
    """

    HEADER_PREFIX = "SERVICE_NAME|"
    FIELD_COUNT = 10
    NUMBER_FIELD_START = 5

    def __init__(self, sm_service_action_output: Union[str, list[str]]):
        """Constructor.

        Args:
            sm_service_action_output (Union[str, list[str]]): Raw output of the sqlite3 query.
        """
        self.service_actions: list[SMServiceActionObject] = []
        self.parse_service_action_output(sm_service_action_output)

    def parse_service_action_output(self, sm_service_action_output: Union[str, list[str]]) -> None:
        """Fill the list of service actions from the raw output.

        Args:
            sm_service_action_output (Union[str, list[str]]): Raw output of the sqlite3 query.

        Raises:
            KeywordException: If a row does not have exactly ten fields or a numeric field is neither a number nor empty.
        """
        lines = sm_service_action_output.splitlines() if isinstance(sm_service_action_output, str) else sm_service_action_output
        for line in lines:
            stripped_line = line.strip()
            if not stripped_line or stripped_line.startswith(self.HEADER_PREFIX) or stripped_line.endswith("$"):
                continue
            fields = stripped_line.split("|")
            if len(fields) != self.FIELD_COUNT:
                raise KeywordException(f"Unexpected SERVICE_ACTIONS row: '{stripped_line}'")
            number_texts = fields[self.NUMBER_FIELD_START :]
            if not all(number_text == "" or number_text.isdigit() for number_text in number_texts):
                raise KeywordException(f"Unexpected SERVICE_ACTIONS row: '{stripped_line}'")
            number_fields = [int(number_text) if number_text else None for number_text in number_texts]
            self.service_actions.append(SMServiceActionObject(*fields[: self.NUMBER_FIELD_START], *number_fields))

    def get_service_actions(self) -> list[SMServiceActionObject]:
        """Get all parsed rows.

        Returns:
            list[SMServiceActionObject]: All service action rows.
        """
        return self.service_actions

    def get_service_names(self) -> list[str]:
        """Get the distinct service names, in the order they appear.

        Returns:
            list[str]: Distinct service names.
        """
        service_names = []
        for service_action in self.service_actions:
            if service_action.get_service_name() not in service_names:
                service_names.append(service_action.get_service_name())
        return service_names

    def get_service_names_with_plugin_type(self, plugin_type: str) -> list[str]:
        """Get the distinct names of services that have at least one row with the plugin type.

        Args:
            plugin_type (str): Plugin type to look for (for example 'sysd-service').

        Returns:
            list[str]: Distinct service names.
        """
        service_names = []
        for service_action in self.service_actions:
            if service_action.get_plugin_type() == plugin_type and service_action.get_service_name() not in service_names:
                service_names.append(service_action.get_service_name())
        return service_names

    def is_service_present(self, service_name: str) -> bool:
        """Check whether the service has rows in the output.

        Args:
            service_name (str): SM service name.

        Returns:
            bool: True if the service has at least one row, False otherwise.
        """
        return service_name in self.get_service_names()

    def get_actions_for_service(self, service_name: str) -> list[SMServiceActionObject]:
        """Get the rows of one service.

        Args:
            service_name (str): SM service name.

        Returns:
            list[SMServiceActionObject]: Rows of the service.

        Raises:
            KeywordException: If the service has no rows.
        """
        service_actions = [service_action for service_action in self.service_actions if service_action.get_service_name() == service_name]
        if not service_actions:
            raise KeywordException(f"Service '{service_name}' has no rows in SERVICE_ACTIONS")
        return service_actions

    def get_service_action(self, service_name: str, action: str) -> SMServiceActionObject:
        """Get the row of one action of one service.

        Args:
            service_name (str): SM service name.
            action (str): SM action (for example 'enable').

        Returns:
            SMServiceActionObject: The row of the action.

        Raises:
            KeywordException: If the service has no row for the action.
        """
        for service_action in self.get_actions_for_service(service_name):
            if service_action.get_action() == action:
                return service_action
        raise KeywordException(f"Service '{service_name}' has no '{action}' row in SERVICE_ACTIONS")

    def get_action_names_for_service(self, service_name: str) -> list[str]:
        """Get the action names of one service.

        Args:
            service_name (str): SM service name.

        Returns:
            list[str]: Action names of the service.
        """
        return [service_action.get_action() for service_action in self.get_actions_for_service(service_name)]

    def get_plugin_differences(self, plugin_type: str, expected_command_by_action: dict[str, str], legacy_plugin_types: list[str]) -> list[str]:
        """Compare the plugin columns of every service with the rules of the systemd plugin.

        A service with at least one row of the plugin type is converted and must have exactly the expected actions, each with the
        plugin type, a systemd unit name (ending in '.service') and the expected command. Any other service must use a legacy plugin.

        Args:
            plugin_type (str): Plugin type of the converted services (for example 'sysd-service').
            expected_command_by_action (dict[str, str]): Expected plugin command by SM action name for the converted services.
            legacy_plugin_types (list[str]): Plugin types a service that is not converted may use.

        Returns:
            list[str]: One text per difference; empty when every service follows the rules.
        """
        converted_services = self.get_service_names_with_plugin_type(plugin_type)
        differences = []
        for service_name in self.get_service_names():
            if service_name in converted_services:
                differences.extend(self._get_converted_service_differences(service_name, plugin_type, expected_command_by_action))
            else:
                for service_action in self.get_actions_for_service(service_name):
                    if service_action.get_plugin_type() not in legacy_plugin_types:
                        differences.append(f"{service_name} {service_action.get_action()}: plugin type '{service_action.get_plugin_type()}' is not one of {legacy_plugin_types}")
        return differences

    def _get_converted_service_differences(self, service_name: str, plugin_type: str, expected_command_by_action: dict[str, str]) -> list[str]:
        """Compare the rows of one converted service with the rules of the systemd plugin.

        Args:
            service_name (str): SM service name.
            plugin_type (str): Expected plugin type (for example 'sysd-service').
            expected_command_by_action (dict[str, str]): Expected plugin command by SM action name.

        Returns:
            list[str]: One text per difference; empty when the service follows the rules.
        """
        differences = []
        action_names = sorted(self.get_action_names_for_service(service_name))
        if action_names != sorted(expected_command_by_action):
            differences.append(f"{service_name}: actions {action_names}, expected {sorted(expected_command_by_action)}")
        for service_action in self.get_actions_for_service(service_name):
            row_name = f"{service_name} {service_action.get_action()}"
            if service_action.get_plugin_type() != plugin_type:
                differences.append(f"{row_name}: plugin type '{service_action.get_plugin_type()}', expected '{plugin_type}'")
                continue
            if not service_action.get_plugin_name().endswith(".service"):
                differences.append(f"{row_name}: plugin name '{service_action.get_plugin_name()}' is not a systemd unit")
            expected_command = expected_command_by_action.get(service_action.get_action())
            if expected_command is not None and service_action.get_plugin_command() != expected_command:
                differences.append(f"{row_name}: command '{service_action.get_plugin_command()}', expected '{expected_command}'")
        return differences
