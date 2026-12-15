class SMDumpObject:
    """Represents one row of the sm-dump output, either a service group or a service."""

    def __init__(self, name: str, desired_state: str, state: str, status: str):
        """Constructor.

        Args:
            name (str): Name of the service group or service.
            desired_state (str): Desired state column (for example 'enabled-active').
            state (str): Current state column (for example 'enabled-active').
            status (str): Optional trailing text of the row (for example 'failed'); empty when absent.
        """
        self.name = name
        self.desired_state = desired_state
        self.state = state
        self.status = status

    def get_name(self) -> str:
        """Get the name.

        Returns:
            str: Name of the service group or service.
        """
        return self.name

    def get_desired_state(self) -> str:
        """Get the desired state.

        Returns:
            str: Desired state column.
        """
        return self.desired_state

    def get_state(self) -> str:
        """Get the current state.

        Returns:
            str: Current state column.
        """
        return self.state

    def get_status(self) -> str:
        """Get the optional trailing text of the row.

        Returns:
            str: Trailing text, empty when absent.
        """
        return self.status

    def __str__(self) -> str:
        """Human readable representation.

        Returns:
            str: Name, desired state, state and status.
        """
        return f"{self.name} desired={self.desired_state} state={self.state} status={self.status}"
