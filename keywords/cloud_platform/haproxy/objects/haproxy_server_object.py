class HaproxyServerObject:
    """
    Class to hold one 'server' line of the HAProxy configuration

    A backend server line has the form 'server <name> <address>:<port> <options>', for example
    'server controller-0 192.168.206.2:16443 check inter 2000 rise 2 fall 3'.
    """

    def __init__(self, line: str):
        """
        Constructor

        Args:
            line (str): the 'server' line, as written in haproxy.cfg
        """
        self.line = line.strip()
        words = self.line.split()
        self.name = words[1]
        self.address, _, self.port = words[2].rpartition(":")
        self.address = self.address.strip("[]")
        self.options = words[3:]

    def get_name(self) -> str:
        """
        Getter for the server name

        Returns:
            str: the name of the server
        """
        return self.name

    def get_address(self) -> str:
        """
        Getter for the server address

        Returns:
            str: the address of the server, without the brackets of an IPv6 address
        """
        return self.address

    def get_port(self) -> str:
        """
        Getter for the server port

        Returns:
            str: the port of the server
        """
        return self.port

    def get_options(self) -> list[str]:
        """
        Getter for the options of the server

        Returns:
            list[str]: the words that follow the address of the server
        """
        return self.options

    def get_line(self) -> str:
        """
        Getter for the configuration line

        Returns:
            str: the stripped server line
        """
        return self.line

    def __str__(self) -> str:
        """
        Returns the configuration line

        Returns:
            str: the stripped server line
        """
        return self.line
