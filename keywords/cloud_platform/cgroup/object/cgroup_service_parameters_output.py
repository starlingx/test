from keywords.cloud_platform.system.service.objects.system_service_parameter_list_output import SystemServiceParameterListOutput


class CgroupServiceParametersOutput:
    """Selects the cgroup related service parameters from a 'system service-parameter-list' output.

    A parameter is cgroup related when its name contains 'cgroup', such as cgroup_v2_enabled
    or the kubelet cgroupDriver and cgroupRoot.
    """

    NAME_MARKER = "cgroup"

    def __init__(self, service_parameter_list: SystemServiceParameterListOutput) -> None:
        """Initialize CgroupServiceParametersOutput.

        Args:
            service_parameter_list (SystemServiceParameterListOutput): The parsed service parameter list.
        """
        self.parameters = [parameter for parameter in service_parameter_list.get_parameters() if self.NAME_MARKER in parameter.get_name().lower()]

    def has_parameters(self) -> bool:
        """Check whether the list has at least one cgroup related service parameter.

        Returns:
            bool: True if at least one cgroup related parameter is present.
        """
        return len(self.parameters) > 0

    def get_parameter_summaries(self) -> list[str]:
        """Get one line per cgroup related service parameter, in a stable order.

        Returns:
            list[str]: Lines such as 'platform/config/cgroup_v2_enabled = true', sorted so that two lists compare equal when they hold the same parameters.
        """
        return sorted(f"{parameter.get_service()}/{parameter.get_section()}/{parameter.get_name()} = {parameter.get_value()}" for parameter in self.parameters)
