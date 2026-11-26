"""One line of the nfv-vim log."""


class NfvVimLogEntryObject:
    """One line of /var/log/nfv-vim.log.

    A line looks like:
    '2026-01-01T10:00:00.000 controller-0  VIM_Thread[ 1234]  INFO  _instance_director.py.147  Instance action allowed for vm-1, action_type=stop'
    """

    def __init__(self) -> None:
        """Initialize an empty entry."""
        self.timestamp = ""
        self.host_name = ""
        self.level = ""
        self.source = ""
        self.message = ""

    def set_timestamp(self, timestamp: str) -> None:
        """Set the timestamp.

        Args:
            timestamp (str): ISO timestamp as logged, e.g. '2026-01-01T10:00:00.000'.
        """
        self.timestamp = timestamp

    def get_timestamp(self) -> str:
        """Get the timestamp.

        Returns:
            str: ISO timestamp as logged.
        """
        return self.timestamp

    def set_host_name(self, host_name: str) -> None:
        """Set the controller that wrote the line.

        Args:
            host_name (str): Controller name.
        """
        self.host_name = host_name

    def get_host_name(self) -> str:
        """Get the controller that wrote the line.

        Returns:
            str: Controller name.
        """
        return self.host_name

    def set_level(self, level: str) -> None:
        """Set the log level.

        Args:
            level (str): Log level, e.g. 'INFO'.
        """
        self.level = level

    def get_level(self) -> str:
        """Get the log level.

        Returns:
            str: Log level.
        """
        return self.level

    def set_source(self, source: str) -> None:
        """Set the source file and line.

        Args:
            source (str): Source, e.g. '_instance_director.py.147'.
        """
        self.source = source

    def get_source(self) -> str:
        """Get the source file and line.

        Returns:
            str: Source file and line.
        """
        return self.source

    def set_message(self, message: str) -> None:
        """Set the message.

        Args:
            message (str): Log message.
        """
        self.message = message

    def get_message(self) -> str:
        """Get the message.

        Returns:
            str: Log message.
        """
        return self.message

    def __str__(self) -> str:
        """Return the entry as one line.

        Returns:
            str: Timestamp, host, level and message.
        """
        return f"{self.timestamp} {self.host_name} {self.level} {self.message}"
