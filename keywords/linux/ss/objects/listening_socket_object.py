class ListeningSocketObject:
    """
    Class to hold one listening TCP socket reported by the 'ss' command
    """

    def __init__(self, address: str, port: int, process_name: str):
        """
        Constructor

        Args:
            address (str): the normalized local address the socket is bound to
            port (int): the local port the socket listens on
            process_name (str): the name of the process that owns the socket, empty when 'ss' did not report one
        """
        self.address = address
        self.port = port
        self.process_name = process_name

    def get_address(self) -> str:
        """
        Gets the local address of the socket

        Returns:
            str: the normalized local address the socket is bound to
        """
        return self.address

    def get_port(self) -> int:
        """
        Gets the local port of the socket

        Returns:
            int: the local port the socket listens on
        """
        return self.port

    def get_process_name(self) -> str:
        """
        Gets the name of the process that owns the socket

        Returns:
            str: the process name, empty when 'ss' did not report one
        """
        return self.process_name

    def __str__(self) -> str:
        """
        Gets a human readable representation of the socket

        Returns:
            str: the address, port and owning process of the socket
        """
        return f"{self.address}:{self.port} ({self.process_name or 'unknown process'})"
