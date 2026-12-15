"""Unit tests for ProcessInfoOutput."""

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.process_status.object.process_info_output import ProcessInfoOutput

# Real output of the commands on a controller.
PS_OUTPUT = ["root      -1"]
LIMITS_OUTPUT = ["Max open files            1024                 524288               files     ", "sysadmin@controller-0:~$ "]
ENVIRONMENT_OUTPUT = ["LC_ALL=C", "sysadmin@controller-0:~$ "]
NO_ENVIRONMENT_OUTPUT = ["sysadmin@controller-0:~$ "]


def test_process_info_parses_all_properties():
    """Tests the owner, nice value, limits and environment variable."""
    process_info = ProcessInfoOutput(PS_OUTPUT, LIMITS_OUTPUT, ENVIRONMENT_OUTPUT)

    assert process_info.get_user() == "root"
    assert process_info.get_nice() == -1
    assert process_info.get_open_files_soft_limit() == 1024
    assert process_info.get_open_files_hard_limit() == 524288
    assert process_info.get_environment_value("LC_ALL") == "C"


def test_process_info_environment_variable_not_set():
    """Tests that a variable that is not set gives None."""
    process_info = ProcessInfoOutput(["barbican   0"], LIMITS_OUTPUT, NO_ENVIRONMENT_OUTPUT)

    assert process_info.get_user() == "barbican"
    assert process_info.get_nice() == 0
    assert process_info.get_environment_value("LC_ALL") is None


def test_process_info_accepts_strings_and_unlimited():
    """Tests string inputs and an unlimited open-files limit."""
    limits = "Max open files            unlimited            unlimited            files     "
    process_info = ProcessInfoOutput("root 0", limits, "")

    assert process_info.get_open_files_soft_limit() == ProcessInfoOutput.UNLIMITED
    assert process_info.get_open_files_hard_limit() == ProcessInfoOutput.UNLIMITED


def test_process_info_ps_without_a_process_raises():
    """Tests that an empty ps output raises."""
    try:
        ProcessInfoOutput([], LIMITS_OUTPUT, NO_ENVIRONMENT_OUTPUT)
        assert False, "Should raise for an empty ps output"
    except KeywordException as exception:
        assert "Unexpected ps output" in str(exception)


def test_process_info_ps_nice_not_a_number_raises():
    """Tests that a nice value that is not a number raises."""
    try:
        ProcessInfoOutput(["root high"], LIMITS_OUTPUT, NO_ENVIRONMENT_OUTPUT)
        assert False, "Should raise for a nice value that is not a number"
    except KeywordException as exception:
        assert "Unexpected ps output" in str(exception)


def test_process_info_without_limits_line_raises():
    """Tests that a limits output without the open files line raises."""
    try:
        ProcessInfoOutput(PS_OUTPUT, ["sysadmin@controller-0:~$ "], NO_ENVIRONMENT_OUTPUT)
        assert False, "Should raise when the open files line is missing"
    except KeywordException as exception:
        assert "Max open files" in str(exception)


def test_process_info_limit_not_a_number_raises():
    """Tests that a limit that is neither a number nor unlimited raises."""
    try:
        ProcessInfoOutput(PS_OUTPUT, ["Max open files    lots    1024    files"], NO_ENVIRONMENT_OUTPUT)
        assert False, "Should raise for a limit that is not a number"
    except KeywordException as exception:
        assert "Unexpected open files limit" in str(exception)
