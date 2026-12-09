"""Object for one HAProxy backend server."""


class HaproxyServerObject:
    """One 'server' line of an HAProxy backend."""

    def __init__(self, name: str, address: str, port: int) -> None:
        """Constructor.

        Args:
            name (str): Server name.
            address (str): Server address without brackets.
            port (int): Server port.
        """
        self.name = name
        self.address = address
        self.port = port

    def get_name(self) -> str:
        """Getter for the server name.

        Returns:
            str: Server name.
        """
        return self.name

    def get_address(self) -> str:
        """Getter for the server address.

        Returns:
            str: Server address.
        """
        return self.address

    def get_port(self) -> int:
        """Getter for the server port.

        Returns:
            int: Server port.
        """
        return self.port

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Name, address and port.
        """
        return f"{self.name} {self.address} port {self.port}"
