class CgroupLinesOutput:
    """Base class for outputs parsed from the lines of a command run through sudo.

    The output of a command run with send_as_sudo ends with the shell prompt line, which is dropped
    together with blank lines so that it is never read as command output.
    """

    def __init__(self, raw_output: str | list[str]) -> None:
        """Initialize CgroupLinesOutput.

        Args:
            raw_output (str | list[str]): The command output, as a string or a list of strings.
        """
        chunks = raw_output if isinstance(raw_output, list) else [raw_output or ""]
        stripped_lines = [line.strip() for chunk in chunks for line in chunk.splitlines()]
        self.lines = [line for line in stripped_lines if line and not line.endswith("$")]

    def get_lines(self) -> list[str]:
        """Get the command output lines without blank lines or the shell prompt.

        Returns:
            list[str]: The stripped output lines, in order.
        """
        return self.lines
