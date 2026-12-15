"""Unit tests for SMTableRowsOutput."""

from keywords.cloud_platform.sm.object.sm_table_rows_output import SMTableRowsOutput

# Real sqlite3 output (shortened); send_as_sudo ends the output with the shell prompt.
ROWS_SAMPLE = [
    "barbican-api|disable|1|1|1|20|",
    "barbican-api|enable|2|2|2|20|",
    "",
    "sysadmin@controller-0:~$ ",
]


def test_table_rows_output_skips_blank_and_prompt_lines():
    """Tests that only the data rows are kept, in order."""
    output = SMTableRowsOutput(ROWS_SAMPLE)

    assert output.get_row_texts() == ["barbican-api|disable|1|1|1|20|", "barbican-api|enable|2|2|2|20|"]


def test_table_rows_output_splits_columns_and_keeps_empty_ones():
    """Tests that the columns are split on the separator and an empty last column is kept."""
    output = SMTableRowsOutput(ROWS_SAMPLE)

    assert output.get_rows()[0] == ["barbican-api", "disable", "1", "1", "1", "20", ""]


def test_table_rows_output_accepts_a_string_and_empty_output():
    """Tests a single string with newlines and an output without rows."""
    assert len(SMTableRowsOutput("\n".join(ROWS_SAMPLE)).get_rows()) == 2
    assert SMTableRowsOutput([]).get_rows() == []
    assert SMTableRowsOutput(["sysadmin@controller-0:~$ "]).get_row_texts() == []


def test_table_rows_output_no_differences_ignores_the_order():
    """Tests that the same rows in another order are not a difference."""
    output = SMTableRowsOutput(ROWS_SAMPLE)

    assert output.get_differences(["barbican-api|enable|2|2|2|20|", "barbican-api|disable|1|1|1|20|"]) == []


def test_table_rows_output_differences_are_listed():
    """Tests the missing and the unexpected rows."""
    output = SMTableRowsOutput(ROWS_SAMPLE)

    differences = output.get_differences(["barbican-api|enable|2|2|2|30|", "barbican-api|disable|1|1|1|20|"])

    assert differences == ["missing: barbican-api|enable|2|2|2|30|", "unexpected: barbican-api|enable|2|2|2|20|"]
