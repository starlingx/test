"""One Nova instance action (server event) of a server."""


class ServerEventObject:
    """One Nova instance action, as 'openstack server event list' shows it.

    Each action names what was done to the server (e.g. 'stop', 'evacuate'),
    who requested it, and when it started.
    """

    def __init__(self) -> None:
        """Initialize an empty event."""
        self.action = ""
        self.request_id = ""
        self.user_id = None
        self.project_id = None
        self.start_time = ""
        self.message = None

    def set_action(self, action: str) -> None:
        """Set the action name.

        Args:
            action (str): Action name, e.g. 'stop', 'start', 'evacuate', 'reboot'.
        """
        self.action = action

    def get_action(self) -> str:
        """Get the action name.

        Returns:
            str: Action name.
        """
        return self.action

    def set_request_id(self, request_id: str) -> None:
        """Set the request ID.

        Args:
            request_id (str): Nova request ID of the action.
        """
        self.request_id = request_id

    def get_request_id(self) -> str:
        """Get the request ID.

        Returns:
            str: Nova request ID.
        """
        return self.request_id

    def set_user_id(self, user_id: str) -> None:
        """Set the ID of the user who requested the action.

        Args:
            user_id (str): Keystone user ID, or None when Nova itself issued the action.
        """
        self.user_id = user_id

    def get_user_id(self) -> str:
        """Get the ID of the user who requested the action.

        Returns:
            str: Keystone user ID, or None when Nova itself issued the action
                (e.g. the stop Nova sends for a VM it finds powered off).
        """
        return self.user_id

    def set_project_id(self, project_id: str) -> None:
        """Set the project ID of the request.

        Args:
            project_id (str): Keystone project ID.
        """
        self.project_id = project_id

    def get_project_id(self) -> str:
        """Get the project ID of the request.

        Returns:
            str: Keystone project ID.
        """
        return self.project_id

    def set_start_time(self, start_time: str) -> None:
        """Set the start time.

        Args:
            start_time (str): ISO time as Nova returns it, e.g. '2026-01-01T10:00:00.000000'.
        """
        self.start_time = start_time

    def get_start_time(self) -> str:
        """Get the start time.

        Returns:
            str: ISO time as Nova returns it.
        """
        return self.start_time

    def set_message(self, message: str) -> None:
        """Set the action message.

        Args:
            message (str): Error message of the action, or None.
        """
        self.message = message

    def get_message(self) -> str:
        """Get the action message.

        Returns:
            str: Error message of the action, or None.
        """
        return self.message

    def __str__(self) -> str:
        """Return the event as one line.

        Returns:
            str: Start time, action and user.
        """
        return f"{self.start_time} {self.action} user={self.user_id}"
