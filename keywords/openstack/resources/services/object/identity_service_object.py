"""Keystone catalog service object representation."""


class IdentityServiceObject:
    """Represents a single service registered in the Keystone catalog."""

    def __init__(self) -> None:
        """Initialize an empty IdentityServiceObject."""
        self.service_id = ""
        self.name = ""
        self.service_type = ""
        self.enabled = False

    def get_id(self) -> str:
        """Get the service ID.

        Returns:
            str: Service ID.
        """
        return self.service_id

    def set_id(self, service_id: str) -> None:
        """Set the service ID.

        Args:
            service_id (str): Service ID.
        """
        self.service_id = service_id

    def get_name(self) -> str:
        """Get the service name.

        Returns:
            str: Service name (e.g. 'nova').
        """
        return self.name

    def set_name(self, name: str) -> None:
        """Set the service name.

        Args:
            name (str): Service name.
        """
        self.name = name

    def get_type(self) -> str:
        """Get the service type.

        Returns:
            str: Service type (e.g. 'compute').
        """
        return self.service_type

    def set_type(self, service_type: str) -> None:
        """Set the service type.

        Args:
            service_type (str): Service type.
        """
        self.service_type = service_type

    def is_enabled(self) -> bool:
        """Check whether the service is enabled.

        Returns:
            bool: True if the service is enabled.
        """
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        """Set whether the service is enabled.

        Args:
            enabled (bool): Enabled flag.
        """
        self.enabled = enabled

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"IdentityServiceObject(name={self.name}, type={self.service_type}, id={self.service_id}, enabled={self.enabled})"
