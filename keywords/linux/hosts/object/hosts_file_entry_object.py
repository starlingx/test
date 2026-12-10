"""Object for one /etc/hosts entry."""

from typing import List


class HostsFileEntryObject:
    """One address line of /etc/hosts."""

    def __init__(self, address: str, names: List[str]) -> None:
        """Constructor.

        Args:
            address (str): IP address.
            names (List[str]): Names mapped to the address.
        """
        self.address = address
        self.names = names

    def get_address(self) -> str:
        """Getter for the address.

        Returns:
            str: IP address.
        """
        return self.address

    def get_names(self) -> List[str]:
        """Getter for the names.

        Returns:
            List[str]: Names mapped to the address.
        """
        return self.names

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Address and names.
        """
        return f"{self.address} {' '.join(self.names)}"
