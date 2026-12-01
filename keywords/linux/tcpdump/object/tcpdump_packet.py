"""One IP packet printed by tcpdump."""


class TcpdumpPacket:
    """Describe a captured packet by its addresses, protocol and, for ESP, its SPI."""

    def __init__(self, family: int, source: str, destination: str, protocol: str, source_port: int | None, destination_port: int | None, spi: int | None):
        """Capture one packet.

        Args:
            family (int): 4 or 6.
            source (str): Source address without a port.
            destination (str): Destination address without a port.
            protocol (str): esp, udp-encap-esp, tcp, udp or other.
            source_port (int | None): Source port; None when the packet has none.
            destination_port (int | None): Destination port; None when the packet has none.
            spi (int | None): Security parameter index of an ESP packet; None otherwise.
        """
        self.family = family
        self.source = source
        self.destination = destination
        self.protocol = protocol
        self.source_port = source_port
        self.destination_port = destination_port
        self.spi = spi

    def get_family(self) -> int:
        """Return the IP family.

        Returns:
            int: 4 or 6.
        """
        return self.family

    def get_source(self) -> str:
        """Return the source address.

        Returns:
            str: Source address without a port.
        """
        return self.source

    def get_destination(self) -> str:
        """Return the destination address.

        Returns:
            str: Destination address without a port.
        """
        return self.destination

    def get_protocol(self) -> str:
        """Return the protocol.

        Returns:
            str: esp, udp-encap-esp, tcp, udp or other.
        """
        return self.protocol

    def get_source_port(self) -> int | None:
        """Return the source port.

        Returns:
            int | None: Source port; None when the packet has none.
        """
        return self.source_port

    def get_destination_port(self) -> int | None:
        """Return the destination port.

        Returns:
            int | None: Destination port; None when the packet has none.
        """
        return self.destination_port

    def get_spi(self) -> int | None:
        """Return the security parameter index.

        Returns:
            int | None: SPI of an ESP packet; None for any other packet.
        """
        return self.spi

    def is_esp(self) -> bool:
        """Report whether the packet is ESP, plain or UDP-encapsulated.

        Returns:
            bool: True for an ESP packet.
        """
        return self.protocol in ("esp", "udp-encap-esp")

    def __str__(self) -> str:
        """Describe the packet for logs.

        Returns:
            str: Human-readable packet summary.
        """
        source = self.source if self.source_port is None else f"{self.source}.{self.source_port}"
        destination = self.destination if self.destination_port is None else f"{self.destination}.{self.destination_port}"
        spi = "" if self.spi is None else f" spi=0x{self.spi:08x}"
        return f"{self.protocol} {source} > {destination}{spi}"
