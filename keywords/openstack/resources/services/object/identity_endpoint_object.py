"""Keystone catalog endpoint object representation."""


class IdentityEndpointObject:
    """Represents a single endpoint registered in the Keystone catalog."""

    def __init__(self) -> None:
        """Initialize an empty IdentityEndpointObject."""
        self.endpoint_id = ""
        self.service_id = ""
        self.interface = ""
        self.region_id = ""
        self.url = ""
        self.enabled = False

    def get_id(self) -> str:
        """Get the endpoint ID.

        Returns:
            str: Endpoint ID.
        """
        return self.endpoint_id

    def set_id(self, endpoint_id: str) -> None:
        """Set the endpoint ID.

        Args:
            endpoint_id (str): Endpoint ID.
        """
        self.endpoint_id = endpoint_id

    def get_service_id(self) -> str:
        """Get the ID of the service the endpoint belongs to.

        Returns:
            str: Service ID.
        """
        return self.service_id

    def set_service_id(self, service_id: str) -> None:
        """Set the ID of the service the endpoint belongs to.

        Args:
            service_id (str): Service ID.
        """
        self.service_id = service_id

    def get_interface(self) -> str:
        """Get the endpoint interface.

        Returns:
            str: Interface ('public', 'internal' or 'admin').
        """
        return self.interface

    def set_interface(self, interface: str) -> None:
        """Set the endpoint interface.

        Args:
            interface (str): Interface.
        """
        self.interface = interface

    def get_region_id(self) -> str:
        """Get the endpoint region ID.

        Returns:
            str: Region ID.
        """
        return self.region_id

    def set_region_id(self, region_id: str) -> None:
        """Set the endpoint region ID.

        Args:
            region_id (str): Region ID.
        """
        self.region_id = region_id

    def get_url(self) -> str:
        """Get the endpoint URL.

        Returns:
            str: Endpoint URL.
        """
        return self.url

    def set_url(self, url: str) -> None:
        """Set the endpoint URL.

        Args:
            url (str): Endpoint URL.
        """
        self.url = url

    def is_enabled(self) -> bool:
        """Check whether the endpoint is enabled.

        Returns:
            bool: True if the endpoint is enabled.
        """
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        """Set whether the endpoint is enabled.

        Args:
            enabled (bool): Enabled flag.
        """
        self.enabled = enabled

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"IdentityEndpointObject(interface={self.interface}, url={self.url}, region={self.region_id}, enabled={self.enabled})"
