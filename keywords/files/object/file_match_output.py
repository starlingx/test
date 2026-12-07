class FileMatchOutput:
    """Parses the lines of a file that matched a grep pattern.

    The output of a command run with send_as_sudo ends with the shell prompt line, which is dropped
    together with blank lines so that it is never read as a matching line.
    """

    def __init__(self, raw_output: str | list[str]) -> None:
        """Initialize FileMatchOutput.

        Args:
            raw_output (str | list[str]): The grep output, as a string or a list of strings.
        """
        chunks = raw_output if isinstance(raw_output, list) else [raw_output or ""]
        stripped_lines = [line.strip() for chunk in chunks for line in chunk.splitlines()]
        self.matching_lines = [line for line in stripped_lines if line and not line.endswith("$")]

    def get_matching_lines(self) -> list[str]:
        """Get the file lines that matched the pattern.

        Returns:
            list[str]: Matching lines, empty when nothing matched.
        """
        return self.matching_lines

    def has_matches(self) -> bool:
        """Check whether any file line matched the pattern.

        Returns:
            bool: True if at least one line matched.
        """
        return len(self.matching_lines) > 0
