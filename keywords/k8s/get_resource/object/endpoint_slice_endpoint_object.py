"""One endpoint address published in an EndpointSlice."""


class EndpointSliceEndpointObject:
    """Hold the address, target pod, node and conditions of one EndpointSlice endpoint."""

    def __init__(self, address: str, pod_uid: str | None, pod_name: str | None, node_name: str | None, ready: bool, terminating: bool):
        """Capture one published endpoint.

        Args:
            address (str): Endpoint IP address.
            pod_uid (str | None): UID of the target pod, or None without a target reference.
            pod_name (str | None): Name of the target pod, or None without a target reference.
            node_name (str | None): Node the endpoint runs on, or None when not published.
            ready (bool): Whether the endpoint is ready.
            terminating (bool): Whether the endpoint is terminating.
        """
        self.address = address
        self.pod_uid = pod_uid
        self.pod_name = pod_name
        self.node_name = node_name
        self.ready = ready
        self.terminating = terminating

    def get_address(self) -> str:
        """Return the endpoint address.

        Returns:
            str: Endpoint IP address.
        """
        return self.address

    def get_pod_uid(self) -> str | None:
        """Return the UID of the target pod.

        Returns:
            str | None: Pod UID, or None without a target reference.
        """
        return self.pod_uid

    def get_pod_name(self) -> str | None:
        """Return the name of the target pod.

        Returns:
            str | None: Pod name, or None without a target reference.
        """
        return self.pod_name

    def get_node_name(self) -> str | None:
        """Return the node the endpoint runs on.

        Returns:
            str | None: Node name, or None when not published.
        """
        return self.node_name

    def is_serving(self) -> bool:
        """Tell whether the endpoint is ready and not terminating.

        Returns:
            bool: True when the endpoint serves traffic.
        """
        return self.ready and not self.terminating

    def __str__(self) -> str:
        """Describe the endpoint for logs.

        Returns:
            str: Address, pod, node and conditions.
        """
        return f"{self.address} pod {self.pod_name} ({self.pod_uid}) on {self.node_name}, ready {self.ready}, terminating {self.terminating}"
