"""Unit tests for SystemCTLUnitFilesOutput."""

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.systemctl.object.systemctl_unit_file_state_enum import SystemCTLUnitFileState
from keywords.linux.systemctl.object.systemctl_unit_files_output import SystemCTLUnitFilesOutput

# Real 'systemctl list-unit-files --no-legend' output from a controller.
UNIT_FILES_SAMPLE = [
    "barbican-api.service               static -",
    "barbican-keystone-listener.service static -",
    "keystone.service                   disabled disabled",
]


def test_unit_files_output_parses_rows():
    """Tests that every row becomes an object with its state and preset."""
    output = SystemCTLUnitFilesOutput(UNIT_FILES_SAMPLE)

    assert output.get_unit_file_names() == ["barbican-api.service", "barbican-keystone-listener.service", "keystone.service"]
    assert output.get_unit_files()[0].get_state() == SystemCTLUnitFileState.STATIC
    assert output.get_unit_files()[0].get_preset() == "-"
    assert output.get_unit_files()[2].get_state() == SystemCTLUnitFileState.DISABLED
    assert output.get_unit_files()[2].get_preset() == "disabled"


def test_unit_files_output_skips_the_prompt_line():
    """Tests that the shell prompt at the end of the output is not read as a row."""
    output = SystemCTLUnitFilesOutput(UNIT_FILES_SAMPLE + ["sysadmin@controller-0:~$ "])

    assert len(output.get_unit_files()) == 3


def test_unit_files_output_accepts_a_string():
    """Tests that a single string with newlines is parsed like a list."""
    output = SystemCTLUnitFilesOutput("\n".join(UNIT_FILES_SAMPLE))

    assert len(output.get_unit_files()) == 3


def test_unit_files_output_empty_when_nothing_matches():
    """Tests that an empty output, or only a prompt, gives no unit files."""
    assert SystemCTLUnitFilesOutput([]).get_unit_files() == []
    assert SystemCTLUnitFilesOutput(["sysadmin@controller-0:~$ "]).get_unit_files() == []


def test_unit_files_output_unknown_state_raises():
    """Tests that an unknown state raises."""
    try:
        SystemCTLUnitFilesOutput(["barbican-api.service unknown-state -"])
        assert False, "Should raise for an unknown state"
    except KeywordException as exception:
        assert "unknown-state" in str(exception)


def test_unit_files_output_short_row_raises():
    """Tests that a row with a single column raises."""
    try:
        SystemCTLUnitFilesOutput(["barbican-api.service"])
        assert False, "Should raise for a short row"
    except KeywordException as exception:
        assert "Unexpected list-unit-files row" in str(exception)
