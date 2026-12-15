from typing import Optional


class SMServiceActionObject:
    """Represents one row of the SM database table SERVICE_ACTIONS."""

    def __init__(
        self,
        service_name: str,
        action: str,
        plugin_type: str,
        plugin_name: str,
        plugin_command: str,
        max_failure_retries: Optional[int],
        max_timeout_retries: Optional[int],
        max_total_retries: Optional[int],
        timeout_in_secs: Optional[int],
        interval_in_secs: Optional[int],
    ):
        """Constructor.

        Args:
            service_name (str): SM service name.
            action (str): SM action (for example 'enable').
            plugin_type (str): Plugin type (for example 'sysd-service').
            plugin_name (str): Plugin name (for example 'barbican-api.service').
            plugin_command (str): Plugin command (for example 'start').
            max_failure_retries (Optional[int]): Maximum retries after a failure; None when empty.
            max_timeout_retries (Optional[int]): Maximum retries after a timeout; None when empty.
            max_total_retries (Optional[int]): Maximum retries in total; None when empty.
            timeout_in_secs (Optional[int]): Timeout of the action, in seconds; None when empty.
            interval_in_secs (Optional[int]): Interval of the action, in seconds; None when empty.
        """
        self.service_name = service_name
        self.action = action
        self.plugin_type = plugin_type
        self.plugin_name = plugin_name
        self.plugin_command = plugin_command
        self.max_failure_retries = max_failure_retries
        self.max_timeout_retries = max_timeout_retries
        self.max_total_retries = max_total_retries
        self.timeout_in_secs = timeout_in_secs
        self.interval_in_secs = interval_in_secs

    def get_service_name(self) -> str:
        """Get the service name.

        Returns:
            str: SM service name.
        """
        return self.service_name

    def get_action(self) -> str:
        """Get the action.

        Returns:
            str: SM action.
        """
        return self.action

    def get_plugin_type(self) -> str:
        """Get the plugin type.

        Returns:
            str: Plugin type.
        """
        return self.plugin_type

    def get_plugin_name(self) -> str:
        """Get the plugin name.

        Returns:
            str: Plugin name.
        """
        return self.plugin_name

    def get_plugin_command(self) -> str:
        """Get the plugin command.

        Returns:
            str: Plugin command.
        """
        return self.plugin_command

    def get_max_failure_retries(self) -> Optional[int]:
        """Get the maximum retries after a failure.

        Returns:
            Optional[int]: Maximum retries after a failure; None when empty.
        """
        return self.max_failure_retries

    def get_max_timeout_retries(self) -> Optional[int]:
        """Get the maximum retries after a timeout.

        Returns:
            Optional[int]: Maximum retries after a timeout; None when empty.
        """
        return self.max_timeout_retries

    def get_max_total_retries(self) -> Optional[int]:
        """Get the maximum retries in total.

        Returns:
            Optional[int]: Maximum retries in total; None when empty.
        """
        return self.max_total_retries

    def get_timeout_in_secs(self) -> Optional[int]:
        """Get the timeout of the action.

        Returns:
            Optional[int]: Timeout in seconds; None when empty.
        """
        return self.timeout_in_secs

    def get_interval_in_secs(self) -> Optional[int]:
        """Get the interval of the action.

        Returns:
            Optional[int]: Interval in seconds; None when empty.
        """
        return self.interval_in_secs

    def __str__(self) -> str:
        """Human readable representation.

        Returns:
            str: Service, action, plugin type, plugin name, plugin command and timeout.
        """
        return f"{self.service_name} {self.action} {self.plugin_type} {self.plugin_name} {self.plugin_command} timeout={self.timeout_in_secs}"
