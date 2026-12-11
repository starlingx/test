"""Result object of a TPM command that is expected to possibly fail."""


class TpmCommandResult:
    """Represents the exit code and the output of a TPM command."""

    def __init__(self, return_code: int, output: str):
        """Initialize the command result.

        Args:
            return_code (int): Exit code of the command.
            output (str): Standard output and standard error of the command.
        """
        self._return_code = return_code
        self._output = output

    def get_return_code(self) -> int:
        """Get the exit code.

        Returns:
            int: Exit code of the command.
        """
        return self._return_code

    def get_output(self) -> str:
        """Get the command output.

        Returns:
            str: Standard output and standard error of the command.
        """
        return self._output
