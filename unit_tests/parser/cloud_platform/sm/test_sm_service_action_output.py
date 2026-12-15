"""Unit tests for SMServiceActionOutput."""

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.sm.object.sm_service_action_output import SMServiceActionOutput

# Real sqlite3 output (shortened) from the SM database of a controller. send_as_sudo ends the output with the shell prompt.
SERVICE_ACTION_SAMPLE = [
    "SERVICE_NAME|ACTION|PLUGIN_TYPE|PLUGIN_NAME|PLUGIN_COMMAND|MAX_FAILURE_RETRIES|MAX_TIMEOUT_RETRIES|MAX_TOTAL_RETRIES|TIMEOUT_IN_SECS|INTERVAL_IN_SECS",
    "barbican-api|audit-disabled|sysd-service|barbican-api.service|status|2|2|2|30|0",
    "barbican-api|audit-enabled|sysd-service|barbican-api.service|status|2|2|2|30|0",
    "barbican-api|disable|sysd-service|barbican-api.service|stop|1|1|1|20|",
    "barbican-api|enable|sysd-service|barbican-api.service|start|3|3|3|20|0",
    "cert-mon|audit-disabled|ocf-script|cert-mon|monitor|2|2|2|30|0",
    "cert-mon|disable|ocf-script|cert-mon|stop|3|3|3|60|0",
    "cert-mon|enable|ocf-script|cert-mon|start|3|3|3|30|0",
    "sysadmin@controller-0:~$ ",
]


def test_sm_service_action_output_parses_rows():
    """Tests that the header is skipped and every row becomes an object."""
    output = SMServiceActionOutput(SERVICE_ACTION_SAMPLE)

    assert len(output.get_service_actions()) == 7
    first_action = output.get_service_actions()[0]
    assert first_action.get_service_name() == "barbican-api"
    assert first_action.get_action() == "audit-disabled"
    assert first_action.get_plugin_type() == "sysd-service"
    assert first_action.get_plugin_name() == "barbican-api.service"
    assert first_action.get_plugin_command() == "status"
    assert first_action.get_max_failure_retries() == 2
    assert first_action.get_timeout_in_secs() == 30
    assert first_action.get_interval_in_secs() == 0
    assert output.get_service_action("barbican-api", "disable").get_interval_in_secs() is None


def test_sm_service_action_output_groups_by_service():
    """Tests the distinct service names and the plugin type filter."""
    output = SMServiceActionOutput(SERVICE_ACTION_SAMPLE)

    assert output.get_service_names() == ["barbican-api", "cert-mon"]
    assert output.get_service_names_with_plugin_type("sysd-service") == ["barbican-api"]
    assert output.get_service_names_with_plugin_type("ocf-script") == ["cert-mon"]
    assert output.get_action_names_for_service("cert-mon") == ["audit-disabled", "disable", "enable"]


def test_sm_service_action_output_missing_service_raises():
    """Tests that a service without rows raises."""
    output = SMServiceActionOutput(SERVICE_ACTION_SAMPLE)

    assert output.is_service_present("ipsec-config") is False
    try:
        output.get_actions_for_service("ipsec-config")
        assert False, "Should raise for a service without rows"
    except KeywordException as exception:
        assert "ipsec-config" in str(exception)


def test_sm_service_action_output_bad_row_raises():
    """Tests that a row with the wrong number of fields raises."""
    try:
        SMServiceActionOutput(["barbican-api|enable|sysd-service"])
        assert False, "Should raise for a row with three fields"
    except KeywordException as exception:
        assert "Unexpected SERVICE_ACTIONS row" in str(exception)


def test_sm_service_action_output_gets_one_action_timeout():
    """Tests the row of one action and its timeout."""
    output = SMServiceActionOutput(SERVICE_ACTION_SAMPLE)

    assert output.get_service_action("cert-mon", "disable").get_timeout_in_secs() == 60
    assert output.get_service_action("barbican-api", "enable").get_max_total_retries() == 3
    assert output.get_service_action("barbican-api", "disable").get_max_total_retries() == 1


def test_sm_service_action_output_missing_action_raises():
    """Tests that asking for an action the service does not have raises."""
    output = SMServiceActionOutput(SERVICE_ACTION_SAMPLE)

    try:
        output.get_service_action("cert-mon", "audit-enabled")
        assert False, "Should raise for an action that has no row"
    except KeywordException as exception:
        assert "audit-enabled" in str(exception)


def test_sm_service_action_output_non_numeric_field_raises():
    """Tests that a row with a timeout that is not a number raises."""
    invalid_output = ["barbican-api|enable|sysd-service|barbican-api.service|start|3|3|3|twenty|0"]

    try:
        SMServiceActionOutput(invalid_output)
        assert False, "Should raise for a timeout that is not a number"
    except KeywordException as exception:
        assert "Unexpected SERVICE_ACTIONS row" in str(exception)


EXPECTED_COMMANDS = {"enable": "start", "disable": "stop", "audit-enabled": "status", "audit-disabled": "status"}
LEGACY_PLUGIN_TYPES = ["ocf-script", "lsb-script"]


def _get_plugin_differences(rows: list[str]) -> list[str]:
    """Run get_plugin_differences on the rows with the rules of the systemd plugin.

    Args:
        rows (list[str]): Raw sqlite3 output lines.

    Returns:
        list[str]: The differences found.
    """
    return SMServiceActionOutput(rows).get_plugin_differences("sysd-service", EXPECTED_COMMANDS, LEGACY_PLUGIN_TYPES)


def test_sm_service_action_output_plugin_differences_none():
    """Tests that a converted service following the rules and a legacy service give no difference."""
    assert _get_plugin_differences(SERVICE_ACTION_SAMPLE) == []


def test_sm_service_action_output_plugin_differences_wrong_command():
    """Tests that a wrong command on a converted service is reported."""
    rows = [row.replace("barbican-api|enable|sysd-service|barbican-api.service|start", "barbican-api|enable|sysd-service|barbican-api.service|restart") for row in SERVICE_ACTION_SAMPLE]

    assert _get_plugin_differences(rows) == ["barbican-api enable: command 'restart', expected 'start'"]


def test_sm_service_action_output_plugin_differences_missing_action():
    """Tests that a converted service without one of the four actions is reported."""
    rows = [row for row in SERVICE_ACTION_SAMPLE if not row.startswith("barbican-api|disable|")]

    differences = _get_plugin_differences(rows)

    assert len(differences) == 1
    assert differences[0].startswith("barbican-api: actions ['audit-disabled', 'audit-enabled', 'enable']")


def test_sm_service_action_output_plugin_differences_not_a_unit():
    """Tests that a plugin name that is not a systemd unit is reported."""
    rows = [row.replace("barbican-api|audit-enabled|sysd-service|barbican-api.service", "barbican-api|audit-enabled|sysd-service|barbican-api") for row in SERVICE_ACTION_SAMPLE]

    assert _get_plugin_differences(rows) == ["barbican-api audit-enabled: plugin name 'barbican-api' is not a systemd unit"]


def test_sm_service_action_output_plugin_differences_mixed_plugin_types():
    """Tests that a converted service with one legacy row is reported once, without more noise from that row."""
    rows = [row.replace("barbican-api|enable|sysd-service|barbican-api.service|start", "barbican-api|enable|ocf-script|barbican-api|start") for row in SERVICE_ACTION_SAMPLE]

    assert _get_plugin_differences(rows) == ["barbican-api enable: plugin type 'ocf-script', expected 'sysd-service'"]


def test_sm_service_action_output_plugin_differences_unknown_legacy_type():
    """Tests that a service that is not converted must use one of the legacy plugin types."""
    rows = [row.replace("cert-mon|enable|ocf-script", "cert-mon|enable|python-script") for row in SERVICE_ACTION_SAMPLE]

    assert _get_plugin_differences(rows) == ["cert-mon enable: plugin type 'python-script' is not one of ['ocf-script', 'lsb-script']"]
