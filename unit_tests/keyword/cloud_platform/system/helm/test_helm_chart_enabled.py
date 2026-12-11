"""Unit tests for reading whether a Helm chart of an application is present and enabled."""

from keywords.cloud_platform.system.helm.objects.system_helm_override_list_output import SystemHelmOverrideListOutput
from keywords.cloud_platform.system.helm.objects.system_helm_override_show_output import SystemHelmOverrideShowOutput

HELM_OVERRIDE_LIST = [
    "+------------+----------------------+\n",
    "| chart name | overrides namespaces |\n",
    "+------------+----------------------+\n",
    "| masakari   | ['openstack']        |\n",
    "| nova       | ['openstack']        |\n",
    "+------------+----------------------+\n",
]


def make_helm_override_show(enabled: str) -> list:
    """Make 'system helm-override-show' output with a given 'enabled' attribute.

    Args:
        enabled (str): Value of the 'enabled' attribute, 'true' or 'false'.

    Returns:
        list: Output lines.
    """
    return [
        "+--------------------+-------------------+\n",
        "| Property           | Value             |\n",
        "+--------------------+-------------------+\n",
        f"| attributes         | enabled: {enabled:<8} |\n",
        "|                    |                   |\n",
        "| combined_overrides | {}                |\n",
        "|                    |                   |\n",
        "| name               | masakari          |\n",
        "| namespace          | openstack         |\n",
        "| system_overrides   | {}                |\n",
        "|                    |                   |\n",
        "| user_overrides     | None              |\n",
        "|                    |                   |\n",
        "+--------------------+-------------------+\n",
    ]


def test_chart_enabled_true_is_enabled() -> None:
    """Verify a chart whose 'enabled' attribute is true is reported enabled."""
    assert SystemHelmOverrideShowOutput(make_helm_override_show("true")).get_helm_override_show().is_enabled() is True


def test_chart_enabled_false_is_not_enabled() -> None:
    """Verify a chart whose 'enabled' attribute is false is reported not enabled."""
    assert SystemHelmOverrideShowOutput(make_helm_override_show("false")).get_helm_override_show().is_enabled() is False


def test_attributes_are_kept_as_printed() -> None:
    """Verify the attributes stay the string the command prints, which existing callers compare as text."""
    assert "enabled: true" in SystemHelmOverrideShowOutput(make_helm_override_show("true")).get_helm_override_show().get_attributes()


def test_enabled_attribute_parsing() -> None:
    """Verify the 'enabled' attribute is read from the attributes cell without raising on unexpected text."""
    assert SystemHelmOverrideShowOutput.is_enabled_attribute_true("enabled: true") is True
    assert SystemHelmOverrideShowOutput.is_enabled_attribute_true("enabled: false") is False
    assert SystemHelmOverrideShowOutput.is_enabled_attribute_true("") is False
    assert SystemHelmOverrideShowOutput.is_enabled_attribute_true("not: [valid") is False


def test_chart_presence_in_override_list() -> None:
    """Verify a chart is found in 'system helm-override-list' by its exact name."""
    charts = SystemHelmOverrideListOutput(HELM_OVERRIDE_LIST)
    assert charts.is_chart_present("masakari") is True
    assert charts.is_chart_present("masakar") is False
