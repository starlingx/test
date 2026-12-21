"""Parsed output of ``ip route get``."""

import re

from keywords.python.string import String

DEVICE = re.compile(r"\bdev\s+(\S+)")
SOURCE = re.compile(r"\bsrc\s+(\S+)")


class IPRouteGetOutput:
    """The route the kernel selects to reach one destination address."""

    def __init__(self, output: str | list[str]):
        """Parse the route.

        Args:
            output (str | list[str]): Checked ``ip route get`` output.

        Raises:
            ValueError: If the output names no outgoing device.
        """
        text = String.normalize_command_output(output)
        device = DEVICE.search(text)
        if not device:
            raise ValueError(f"No outgoing device in the route output: {text!r}")
        source = SOURCE.search(text)
        self.interface = device[1]
        self.source = source[1] if source else None
        self.local = text.lstrip().startswith("local")

    def get_interface(self) -> str:
        """Return the outgoing interface.

        Returns:
            str: Name of the device that carries the traffic.
        """
        return self.interface

    def get_source(self) -> str | None:
        """Return the source address the kernel selects.

        Returns:
            str | None: Source address, or None when the output names none.
        """
        return self.source

    def is_local(self) -> bool:
        """Report whether the destination is an address of this host.

        Returns:
            bool: True when the kernel delivers the traffic locally.
        """
        return self.local

    def __str__(self) -> str:
        """Describe the route for logs.

        Returns:
            str: Human-readable route summary.
        """
        return f"dev {self.interface} src {self.source} local={self.local}"
