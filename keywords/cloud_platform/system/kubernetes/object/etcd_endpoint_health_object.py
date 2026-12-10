"""Object for the health of one etcd endpoint."""


class EtcdEndpointHealthObject:
    """Health of one endpoint reported by 'etcdctl endpoint health'."""

    def __init__(self, endpoint: str, healthy: bool) -> None:
        """Constructor.

        Args:
            endpoint (str): Client URL checked.
            healthy (bool): True if the endpoint is healthy.
        """
        self.endpoint = endpoint
        self.healthy = healthy

    def get_endpoint(self) -> str:
        """Getter for the endpoint.

        Returns:
            str: Client URL.
        """
        return self.endpoint

    def is_healthy(self) -> bool:
        """Check whether the endpoint is healthy.

        Returns:
            bool: True if healthy.
        """
        return self.healthy

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Endpoint and health.
        """
        return f"{self.endpoint} healthy={self.healthy}"
