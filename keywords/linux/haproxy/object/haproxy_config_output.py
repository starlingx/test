"""Parser for the backend sections of an HAProxy configuration."""

from typing import List

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.haproxy.object.haproxy_server_object import HaproxyServerObject


class HaproxyConfigOutput:
    """Parsed HAProxy backend servers."""

    def __init__(self, config_lines: List[str]) -> None:
        """Constructor.

        Args:
            config_lines (List[str]): Lines of the configuration file.
        """
        self.backends = {}
        current_backend = None
        for line in config_lines:
            words = line.split()
            if not words:
                continue
            if words[0] == "backend" and len(words) > 1:
                current_backend = words[1]
                self.backends[current_backend] = []
            elif words[0] in ("frontend", "listen", "global", "defaults"):
                current_backend = None
            elif words[0] == "server" and current_backend and len(words) > 2:
                address, port = words[2].rsplit(":", 1)
                self.backends[current_backend].append(HaproxyServerObject(words[1], address.strip("[]"), int(port)))

    def has_backend(self, backend_name: str) -> bool:
        """Check whether a backend section exists.

        Args:
            backend_name (str): Backend name.

        Returns:
            bool: True if the backend exists.
        """
        return backend_name in self.backends

    def get_backend_servers(self, backend_name: str) -> List[HaproxyServerObject]:
        """Get the servers of a backend.

        Args:
            backend_name (str): Backend name.

        Returns:
            List[HaproxyServerObject]: Servers of the backend.

        Raises:
            KeywordException: If the backend does not exist.
        """
        if not self.has_backend(backend_name):
            raise KeywordException(f"HAProxy backend {backend_name} was not found")
        return self.backends[backend_name]

    def get_backend_addresses(self, backend_name: str) -> List[str]:
        """Get the server addresses of a backend.

        Args:
            backend_name (str): Backend name.

        Returns:
            List[str]: Sorted server addresses.
        """
        return sorted(server.get_address() for server in self.get_backend_servers(backend_name))
