from typing import Union


class SMTableRowsOutput:
    """Parses the rows that sqlite3 prints for a query on the SM database, with '|' as the column separator and no header.

    Blank lines and a shell prompt line at the end of the output are skipped.
    """

    def __init__(self, sm_table_rows_output: Union[str, list[str]]):
        """Constructor.

        Args:
            sm_table_rows_output (Union[str, list[str]]): Raw output of the sqlite3 query.
        """
        lines = sm_table_rows_output.splitlines() if isinstance(sm_table_rows_output, str) else sm_table_rows_output
        stripped_lines = [line.strip() for line in lines]
        self.row_texts = [line for line in stripped_lines if line and not line.endswith("$")]

    def get_row_texts(self) -> list[str]:
        """Get the rows as printed by sqlite3.

        Returns:
            list[str]: One text per row, in the order of the output.
        """
        return self.row_texts

    def get_rows(self) -> list[list[str]]:
        """Get the rows split into columns.

        Returns:
            list[list[str]]: One list of column values per row.
        """
        return [row_text.split("|") for row_text in self.row_texts]

    def get_differences(self, expected_row_texts: list[str]) -> list[str]:
        """Compare the rows with the expected rows, ignoring the order.

        Args:
            expected_row_texts (list[str]): The rows that are expected, in the format sqlite3 prints.

        Returns:
            list[str]: 'missing: <row>' for each expected row that is absent and 'unexpected: <row>' for each row that is not expected; empty when they are the same.
        """
        missing = sorted(set(expected_row_texts) - set(self.row_texts))
        unexpected = sorted(set(self.row_texts) - set(expected_row_texts))
        return [f"missing: {row_text}" for row_text in missing] + [f"unexpected: {row_text}" for row_text in unexpected]
