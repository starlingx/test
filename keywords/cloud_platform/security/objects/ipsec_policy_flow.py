"""One independently observed pod-to-pod flow between two cluster hosts."""


class IPsecPolicyFlow:
    """Describe a client-to-server flow by its hosts, pod addresses, protocol and port."""

    def __init__(self, client_host: str, server_host: str, client_address: str, server_address: str, protocol: str, port: int):
        """Capture the flow.

        Args:
            client_host (str): Cluster-host address of the node running the client pod.
            server_host (str): Cluster-host address of the node running the server pod.
            client_address (str): Client pod address.
            server_address (str): Server endpoint address.
            protocol (str): tcp or udp.
            port (int): Server target port.
        """
        self.client_host = client_host
        self.server_host = server_host
        self.client_address = client_address
        self.server_address = server_address
        self.protocol = protocol
        self.port = port

    def get_client_host(self) -> str:
        """Return the cluster-host address of the client node.

        Returns:
            str: Cluster-host address of the node running the client pod.
        """
        return self.client_host

    def get_server_host(self) -> str:
        """Return the cluster-host address of the server node.

        Returns:
            str: Cluster-host address of the node running the server pod.
        """
        return self.server_host

    def get_client_address(self) -> str:
        """Return the client pod address.

        Returns:
            str: Client pod address.
        """
        return self.client_address

    def get_server_address(self) -> str:
        """Return the server endpoint address.

        Returns:
            str: Server endpoint address.
        """
        return self.server_address

    def get_protocol(self) -> str:
        """Return the protocol.

        Returns:
            str: tcp or udp.
        """
        return self.protocol

    def get_port(self) -> int:
        """Return the server target port.

        Returns:
            int: Server target port.
        """
        return self.port

    def __str__(self) -> str:
        """Describe the flow for logs.

        Returns:
            str: Human-readable flow summary.
        """
        return f"{self.protocol}/{self.port} {self.client_address} on {self.client_host} -> {self.server_address} on {self.server_host}"
