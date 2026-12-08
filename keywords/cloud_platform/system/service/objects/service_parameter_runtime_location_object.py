class ServiceParameterRuntimeLocationObject:
    """Where a service parameter value lands in a configuration file on the host, and how to read it back."""

    def __init__(self, config_file: str, line_pattern: str, field_separator: str, field_index: int):
        """Constructor.

        Args:
            config_file (str): Path of the configuration file on the host, e.g. '/etc/keystone/keystone.conf'.
            line_pattern (str): grep pattern of the line that holds the value, e.g. '^expiration *='.
            field_separator (str): Field separator of that line, e.g. '='.
            field_index (int): 1-based index of the field that holds the value.
        """
        self.config_file = config_file
        self.line_pattern = line_pattern
        self.field_separator = field_separator
        self.field_index = field_index

    def get_config_file(self) -> str:
        """Getter for the configuration file path.

        Returns:
            str: Path of the configuration file on the host.
        """
        return self.config_file

    def get_line_pattern(self) -> str:
        """Getter for the line pattern.

        Returns:
            str: grep pattern of the line that holds the value.
        """
        return self.line_pattern

    def get_field_separator(self) -> str:
        """Getter for the field separator.

        Returns:
            str: Field separator of the line.
        """
        return self.field_separator

    def get_field_index(self) -> int:
        """Getter for the field index.

        Returns:
            int: 1-based index of the field that holds the value.
        """
        return self.field_index
