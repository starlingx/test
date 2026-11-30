"""Kernel IPsec transform state read from ``ip -s xfrm state``."""


class IPsecXfrmState:
    """One kernel IPsec state with its identity, mode and usage counters."""

    def __init__(self, source: str, destination: str, protocol: str, spi: int, reqid: int, mode: str, selector_source: str | None, selector_destination: str | None, byte_count: int, packet_count: int, direction: str | None = None):
        """Capture a single kernel state.

        Args:
            source (str): Outer source address.
            destination (str): Outer destination address.
            protocol (str): IPsec protocol, such as esp.
            spi (int): Security parameter index.
            reqid (int): Request identifier shared by the paired states.
            mode (str): transport or tunnel.
            selector_source (str | None): Selector source network, absent for tunnel states.
            selector_destination (str | None): Selector destination network, absent for tunnel states.
            byte_count (int): Bytes processed by this state.
            packet_count (int): Packets processed by this state.
            direction (str | None): in, out or fwd when the kernel reports it.
        """
        self.source = source
        self.destination = destination
        self.protocol = protocol
        self.spi = spi
        self.reqid = reqid
        self.mode = mode
        self.selector_source = selector_source
        self.selector_destination = selector_destination
        self.byte_count = byte_count
        self.packet_count = packet_count
        self.direction = direction

    def get_source(self) -> str:
        """Return the outer source address.

        Returns:
            str: Outer source address.
        """
        return self.source

    def get_destination(self) -> str:
        """Return the outer destination address.

        Returns:
            str: Outer destination address.
        """
        return self.destination

    def get_protocol(self) -> str:
        """Return the IPsec protocol.

        Returns:
            str: IPsec protocol, such as esp.
        """
        return self.protocol

    def get_spi(self) -> int:
        """Return the security parameter index.

        Returns:
            int: Security parameter index.
        """
        return self.spi

    def get_reqid(self) -> int:
        """Return the request identifier.

        Returns:
            int: Request identifier.
        """
        return self.reqid

    def get_mode(self) -> str:
        """Return the encapsulation mode.

        Returns:
            str: transport or tunnel.
        """
        return self.mode

    def get_selector_source(self) -> str | None:
        """Return the selector source network.

        Returns:
            str | None: Selector source network; None when the kernel prints no selector.
        """
        return self.selector_source

    def get_selector_destination(self) -> str | None:
        """Return the selector destination network.

        Returns:
            str | None: Selector destination network; None when the kernel prints no selector.
        """
        return self.selector_destination

    def get_byte_count(self) -> int:
        """Return the bytes processed by this state.

        Returns:
            int: Byte counter.
        """
        return self.byte_count

    def get_packet_count(self) -> int:
        """Return the packets processed by this state.

        Returns:
            int: Packet counter.
        """
        return self.packet_count

    def get_direction(self) -> str | None:
        """Return the direction when the kernel reports one.

        Returns:
            str | None: in, out, fwd or None.
        """
        return self.direction

    def __eq__(self, other: object) -> bool:
        """Compare every observed field.

        Args:
            other (object): Value to compare.

        Returns:
            bool: Whether the other value is an identical kernel state.
        """
        return isinstance(other, IPsecXfrmState) and vars(self) == vars(other)

    def __repr__(self) -> str:
        """Describe the state inside containers, such as the evidence dictionaries.

        Returns:
            str: Same text as str().
        """
        return str(self)

    def __str__(self) -> str:
        """Describe the state for logs.

        Returns:
            str: Human-readable state summary.
        """
        return f"{self.protocol} spi=0x{self.spi:08x} {self.source}->{self.destination} mode={self.mode} reqid={self.reqid} dir={self.direction} bytes={self.byte_count} packets={self.packet_count}"
