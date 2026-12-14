"""Unit tests for CgroupServiceParametersOutput."""

from keywords.cloud_platform.cgroup.object.cgroup_service_parameters_output import CgroupServiceParametersOutput
from keywords.cloud_platform.system.service.objects.system_service_parameter_list_output import SystemServiceParameterListOutput

SEPARATOR = "+--------------------------------------+------------+---------+--------------------------------+-----------+-------------+----------+\n"
HEADER = "| uuid                                 | service    | section | name                           | value     | personality | resource |\n"


def _row(uuid: str, service: str, section: str, name: str, value: str) -> str:
    """Build one service parameter table row.

    Args:
        uuid (str): The parameter UUID.
        service (str): The service name.
        section (str): The section name.
        name (str): The parameter name.
        value (str): The parameter value.

    Returns:
        str: The table row.
    """
    return f"| {uuid:<36} | {service:<10} | {section:<7} | {name:<30} | {value:<9} | {'None':<11} | {'None':<8} |\n"


def _parameter_list(rows: list[str]) -> SystemServiceParameterListOutput:
    """Build a SystemServiceParameterListOutput from table rows.

    Args:
        rows (list[str]): The parameter table rows.

    Returns:
        SystemServiceParameterListOutput: The parsed output.
    """
    return SystemServiceParameterListOutput([SEPARATOR, HEADER, SEPARATOR, *rows, SEPARATOR])


def test_only_cgroup_parameters_are_selected() -> None:
    """Parameters whose name does not contain cgroup are left out, whatever their service."""
    output = CgroupServiceParametersOutput(
        _parameter_list(
            [
                _row("09596b84-39dd-4bab-abad-525a8b2f8d09", "platform", "config", "cgroup_v2_enabled", "true"),
                _row("4170e726-046f-41d5-ac01-1f565a89f116", "platform", "config", "cpu_max_freq_min_percentage", "80"),
                _row("d0d1dd71-d2a2-47ab-b25b-57a6c1620f3a", "kubernetes", "kubelet", "cgroupDriver", "systemd"),
                _row("e821a5a2-8968-4912-a9e1-e57065ffb1ba", "kubernetes", "kubelet", "cgroupRoot", "/k8sinfra"),
            ]
        )
    )
    assert output.has_parameters() is True
    assert output.get_parameter_summaries() == [
        "kubernetes/kubelet/cgroupDriver = systemd",
        "kubernetes/kubelet/cgroupRoot = /k8sinfra",
        "platform/config/cgroup_v2_enabled = true",
    ]


def test_summaries_are_sorted_so_the_same_parameters_compare_equal() -> None:
    """The same parameters listed in a different order give equal summaries."""
    first = CgroupServiceParametersOutput(_parameter_list([_row("a" * 36, "kubernetes", "kubelet", "cgroupRoot", "/k8sinfra"), _row("b" * 36, "platform", "config", "cgroup_v2_enabled", "true")]))
    second = CgroupServiceParametersOutput(_parameter_list([_row("b" * 36, "platform", "config", "cgroup_v2_enabled", "true"), _row("a" * 36, "kubernetes", "kubelet", "cgroupRoot", "/k8sinfra")]))
    assert first.get_parameter_summaries() == second.get_parameter_summaries()


def test_a_changed_value_makes_the_summaries_differ() -> None:
    """A parameter whose value changed is not equal to the recorded one."""
    before = CgroupServiceParametersOutput(_parameter_list([_row("a" * 36, "platform", "config", "cgroup_v2_enabled", "true")]))
    after = CgroupServiceParametersOutput(_parameter_list([_row("a" * 36, "platform", "config", "cgroup_v2_enabled", "false")]))
    assert before.get_parameter_summaries() != after.get_parameter_summaries()


def test_a_missing_parameter_makes_the_summaries_differ() -> None:
    """A parameter that disappeared is not equal to the recorded list."""
    before = CgroupServiceParametersOutput(_parameter_list([_row("a" * 36, "platform", "config", "cgroup_v2_enabled", "true"), _row("b" * 36, "kubernetes", "kubelet", "cgroupRoot", "/k8sinfra")]))
    after = CgroupServiceParametersOutput(_parameter_list([_row("b" * 36, "kubernetes", "kubelet", "cgroupRoot", "/k8sinfra")]))
    assert before.get_parameter_summaries() != after.get_parameter_summaries()


def test_a_list_without_cgroup_parameters_has_none() -> None:
    """With no cgroup parameter in the list, has_parameters is False and the summaries are empty."""
    output = CgroupServiceParametersOutput(_parameter_list([_row("a" * 36, "platform", "config", "sctp_autoload", "enabled")]))
    assert output.has_parameters() is False
    assert output.get_parameter_summaries() == []
