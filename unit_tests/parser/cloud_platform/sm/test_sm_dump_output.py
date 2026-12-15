"""Unit tests for SMDumpOutput."""

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.sm.object.sm_dump_output import SMDumpOutput

# Real sm-dump output (shortened) from a controller. send_as_sudo ends the output with the shell prompt.
SM_DUMP_SAMPLE = [
    "",
    "-Service_Groups------------------------------------------------------------------------",
    "oam-services                     active               active                         ",
    "cloud-services                   active               active               failed    ",
    "",
    "---------------------------------------------------------------------------------------",
    "",
    "-Services------------------------------------------------------------------------------",
    "barbican-api                     enabled-active       enabled-active                  ",
    "barbican-worker                  enabled-active       enabled-active       failed     ",
    "cert-alarm                       enabled-standby      disabled                        ",
    "------------------------------------------------------------------------------",
    "sysadmin@controller-0:~$ ",
]


def test_sm_dump_output_parses_groups_and_services():
    """Tests that groups and services are split into their own lists."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)

    assert len(sm_dump_output.get_service_groups()) == 2
    assert len(sm_dump_output.get_services()) == 3


def test_sm_dump_output_parses_service_columns():
    """Tests the state columns and the optional trailing status."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)

    barbican_api = sm_dump_output.get_service("barbican-api")
    assert barbican_api.get_desired_state() == "enabled-active"
    assert barbican_api.get_state() == "enabled-active"
    assert barbican_api.get_status() == ""

    assert sm_dump_output.get_service("barbican-worker").get_status() == "failed"
    assert sm_dump_output.get_service("cert-alarm").get_state() == "disabled"
    assert sm_dump_output.get_service_group("cloud-services").get_status() == "failed"


def test_sm_dump_output_accepts_a_string():
    """Tests that a single string with newlines is parsed like a list."""
    sm_dump_output = SMDumpOutput("\n".join(SM_DUMP_SAMPLE))

    assert sm_dump_output.is_service_present("barbican-api") is True
    assert sm_dump_output.is_service_present("ipsec-config") is False


def test_sm_dump_output_missing_service_raises():
    """Tests that asking for a service that is not listed raises."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)

    try:
        sm_dump_output.get_service("ipsec-config")
        assert False, "Should raise for a service that is not listed"
    except KeywordException as exception:
        assert "ipsec-config" in str(exception)


def test_sm_dump_output_short_row_raises():
    """Tests that a row with fewer than three columns raises."""
    invalid_output = ["-Services------", "barbican-api enabled-active"]

    try:
        SMDumpOutput(invalid_output)
        assert False, "Should raise for a short row"
    except KeywordException as exception:
        assert "Unexpected sm-dump row" in str(exception)


def test_sm_dump_output_listed_service_names():
    """Tests that only the listed services are returned, in the order they were asked for."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)

    assert sm_dump_output.get_listed_service_names(["cert-alarm", "ipsec-config", "barbican-api"]) == ["cert-alarm", "barbican-api"]


def test_sm_dump_output_state_differences_none():
    """Tests that services in the expected states give no difference."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)
    expected_states = {"barbican-api": ("enabled-active", "enabled-active"), "cert-alarm": ("enabled-standby", "disabled")}

    assert sm_dump_output.get_state_differences(expected_states) == []


def test_sm_dump_output_state_differences_are_listed():
    """Tests a service in another state and a service that is not listed."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)
    expected_states = {"cert-alarm": ("enabled-active", "enabled-active"), "ipsec-config": ("enabled-active", "enabled-active")}

    assert sm_dump_output.get_state_differences(expected_states) == [
        "cert-alarm: enabled-standby disabled (expected enabled-active enabled-active)",
        "ipsec-config: not listed",
    ]


def test_sm_dump_output_service_names_not_listed():
    """Tests that the services sm-dump does not list are returned in the given order."""
    sm_dump_output = SMDumpOutput(SM_DUMP_SAMPLE)

    assert sm_dump_output.get_service_names_not_listed(["keystone", "barbican-api", "ipsec-config"]) == ["keystone", "ipsec-config"]
    assert sm_dump_output.get_service_names_not_listed(["barbican-api", "cert-alarm"]) == []
