from keywords.cloud_platform.haproxy.objects.haproxy_server_object import HaproxyServerObject
from keywords.network.ip_address_keywords import IPAddressKeywords


class HaproxyConfigOutput:
    """
    Class to parse the content of haproxy.cfg
    """

    def __init__(self, config_lines: str | list[str]):
        """
        Constructor

        Args:
            config_lines (str | list[str]): the content of haproxy.cfg, as text or as a list of lines
        """
        lines = config_lines.splitlines() if isinstance(config_lines, str) else [line for chunk in config_lines for line in chunk.splitlines()]
        self.servers: list[HaproxyServerObject] = []
        for line in lines:
            words = line.split()
            # A server line needs a name and an address, anything shorter is not a backend server.
            if len(words) >= 3 and words[0] == "server":
                self.servers.append(HaproxyServerObject(line))

    def get_servers(self) -> list[HaproxyServerObject]:
        """
        Getter for all the backend servers

        Returns:
            list[HaproxyServerObject]: every 'server' line of the configuration
        """
        return self.servers

    def get_servers_with_addresses(self, addresses: list[str]) -> list[HaproxyServerObject]:
        """
        Gets the backend servers that point at one of the given addresses

        The address is read from the third word of the server line, instead of searching the whole
        configuration for the address text.

        Args:
            addresses (list[str]): the normalized addresses to look for

        Returns:
            list[HaproxyServerObject]: the servers whose address is one of the given addresses
        """
        return [server for server in self.servers if IPAddressKeywords.normalize_ip_address(server.get_address()) in addresses]
