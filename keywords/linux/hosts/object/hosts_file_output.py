"""Parser for /etc/hosts."""

from typing import List

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.hosts.object.hosts_file_entry_object import HostsFileEntryObject


class HostsFileOutput:
    """Parsed /etc/hosts entries."""

    def __init__(self, hosts_lines: List[str]) -> None:
        """Constructor.

        Args:
            hosts_lines (List[str]): Lines of the file.
        """
        self.entries = []
        for line in hosts_lines:
            words = line.split("#", 1)[0].split()
            if len(words) > 1:
                self.entries.append(HostsFileEntryObject(words[0], words[1:]))

    def get_entries(self) -> List[HostsFileEntryObject]:
        """Getter for all entries.

        Returns:
            List[HostsFileEntryObject]: All entries.
        """
        return self.entries

    def get_addresses_for_name(self, name: str) -> List[str]:
        """Get every address listed for a name, including repeats.

        Args:
            name (str): Exact host name.

        Returns:
            List[str]: Addresses in file order.
        """
        return [entry.get_address() for entry in self.entries if name in entry.get_names()]

    def get_address_for_name(self, name: str) -> str:
        """Get the single address of a name.

        Args:
            name (str): Exact host name.

        Returns:
            str: The address.

        Raises:
            KeywordException: If the name does not have exactly one address.
        """
        addresses = self.get_addresses_for_name(name)
        if len(addresses) != 1:
            raise KeywordException(f"Expected one address for {name}, found {addresses}")
        return addresses[0]

    def get_https_url_for_name(self, name: str, port: int) -> str:
        """Build an HTTPS URL for the single address of a name.

        Args:
            name (str): Exact host name.
            port (int): Port number.

        Returns:
            str: The URL, with IPv6 addresses in brackets.
        """
        address = self.get_address_for_name(name)
        host = f"[{address}]" if ":" in address else address
        return f"https://{host}:{port}"
