from typing import Union

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.sm.object.sm_dump_object import SMDumpObject


class SMDumpOutput:
    """Parses the output of 'sm-dump' into service group and service objects.

    The output of a command run with send_as_sudo ends with the shell prompt line, which is skipped.
    """

    SERVICE_GROUPS_SECTION = "-Service_Groups"
    SERVICES_SECTION = "-Services"

    def __init__(self, sm_dump_output: Union[str, list[str]]):
        """Constructor.

        Args:
            sm_dump_output (Union[str, list[str]]): Raw output of 'sm-dump'.
        """
        self.service_groups: list[SMDumpObject] = []
        self.services: list[SMDumpObject] = []
        self.parse_sm_dump_output(sm_dump_output)

    def parse_sm_dump_output(self, sm_dump_output: Union[str, list[str]]) -> None:
        """Fill the service group and service lists from the raw output.

        Args:
            sm_dump_output (Union[str, list[str]]): Raw output of 'sm-dump'.

        Raises:
            KeywordException: If a row inside a section has fewer than three columns.
        """
        lines = sm_dump_output.splitlines() if isinstance(sm_dump_output, str) else sm_dump_output
        current_section = None
        for line in lines:
            stripped_line = line.strip()
            if not stripped_line or stripped_line.endswith("$"):
                continue
            if stripped_line.startswith(self.SERVICE_GROUPS_SECTION):
                current_section = self.SERVICE_GROUPS_SECTION
                continue
            if stripped_line.startswith(self.SERVICES_SECTION):
                current_section = self.SERVICES_SECTION
                continue
            if stripped_line.startswith("-") or current_section is None:
                continue

            columns = stripped_line.split()
            if len(columns) < 3:
                raise KeywordException(f"Unexpected sm-dump row: '{stripped_line}'")
            sm_dump_object = SMDumpObject(columns[0], columns[1], columns[2], " ".join(columns[3:]))
            if current_section == self.SERVICE_GROUPS_SECTION:
                self.service_groups.append(sm_dump_object)
            else:
                self.services.append(sm_dump_object)

    def get_service_groups(self) -> list[SMDumpObject]:
        """Get all service group rows.

        Returns:
            list[SMDumpObject]: Service group rows.
        """
        return self.service_groups

    def get_services(self) -> list[SMDumpObject]:
        """Get all service rows.

        Returns:
            list[SMDumpObject]: Service rows.
        """
        return self.services

    def is_service_present(self, service_name: str) -> bool:
        """Check whether a service is listed.

        Args:
            service_name (str): Name of the service.

        Returns:
            bool: True if the service is listed, False otherwise.
        """
        return any(service.get_name() == service_name for service in self.services)

    def get_service(self, service_name: str) -> SMDumpObject:
        """Get one service row.

        Args:
            service_name (str): Name of the service.

        Returns:
            SMDumpObject: The row of the service.

        Raises:
            KeywordException: If the service is not listed.
        """
        for service in self.services:
            if service.get_name() == service_name:
                return service
        raise KeywordException(f"Service '{service_name}' is not listed in sm-dump")

    def get_service_group(self, group_name: str) -> SMDumpObject:
        """Get one service group row.

        Args:
            group_name (str): Name of the service group.

        Returns:
            SMDumpObject: The row of the service group.

        Raises:
            KeywordException: If the service group is not listed.
        """
        for service_group in self.service_groups:
            if service_group.get_name() == group_name:
                return service_group
        raise KeywordException(f"Service group '{group_name}' is not listed in sm-dump")

    def get_listed_service_names(self, service_names: list[str]) -> list[str]:
        """Get the services, among the given ones, that sm-dump lists.

        Args:
            service_names (list[str]): Names of the services to look for.

        Returns:
            list[str]: The names that are listed, in the order of the given names.
        """
        return [service_name for service_name in service_names if self.is_service_present(service_name)]

    def get_service_names_not_listed(self, service_names: list[str]) -> list[str]:
        """Get the services, among the given ones, that sm-dump does not list.

        Args:
            service_names (list[str]): Names of the services to look for.

        Returns:
            list[str]: The names that are not listed, in the order of the given names.
        """
        return [service_name for service_name in service_names if not self.is_service_present(service_name)]

    def get_state_differences(self, expected_states: dict[str, tuple[str, str]]) -> list[str]:
        """Compare the desired state and state of services with the expected ones.

        Args:
            expected_states (dict[str, tuple[str, str]]): Expected (desired state, state) by service name.

        Returns:
            list[str]: One text per service that is not listed or is in another state; empty when all match.
        """
        differences = []
        for service_name, (expected_desired_state, expected_state) in expected_states.items():
            if not self.is_service_present(service_name):
                differences.append(f"{service_name}: not listed")
                continue
            service = self.get_service(service_name)
            if (service.get_desired_state(), service.get_state()) != (expected_desired_state, expected_state):
                differences.append(f"{service_name}: {service.get_desired_state()} {service.get_state()} (expected {expected_desired_state} {expected_state})")
        return differences
