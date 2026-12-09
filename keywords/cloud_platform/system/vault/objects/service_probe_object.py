class ServiceProbeObject:
    """The result of resolving a service name and requesting its health endpoint from inside a pod."""

    def __init__(self, resolved: bool, health_text: str, request_succeeded: bool):
        """Initialize the probe result.

        Args:
            resolved (bool): Whether the name resolved to an address.
            health_text (str): The body of the health response; empty if the request failed.
            request_succeeded (bool): Whether the health request returned a response.
        """
        self.resolved = resolved
        self.health_text = health_text
        self.request_succeeded = request_succeeded

    def is_resolved(self) -> bool:
        """Check whether the service name resolved.

        Returns:
            bool: True if the name resolved to an address.
        """
        return self.resolved

    def has_response(self) -> bool:
        """Check whether the health request returned a response.

        Returns:
            bool: True if the request returned a response.
        """
        return self.request_succeeded

    def is_unsealed_and_initialized(self) -> bool:
        """Check whether the health response says the store is initialized and not sealed.

        Returns:
            bool: True if the response reports ``initialized`` true and ``sealed`` false.
        """
        return '"initialized":true' in self.health_text and '"sealed":false' in self.health_text
