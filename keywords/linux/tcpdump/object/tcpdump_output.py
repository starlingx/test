"""Packets read from a capture with ``tcpdump -nn -r``."""

import ipaddress
import re

from keywords.linux.tcpdump.object.tcpdump_packet import TcpdumpPacket
from keywords.python.string import String

PACKET_LINE = re.compile(r"^\d{2}:\d{2}:\d{2}\.\d+\s+(IP6?)\s+(\S+)\s+>\s+(\S+):\s+(.*)$")
ESP_INFO = re.compile(r"^(UDP-encap:\s+)?ESP\(spi=0x([0-9a-fA-F]+),seq=0x[0-9a-fA-F]+\)")


class TcpdumpOutput:
    """Parse the IP packets of a capture and answer questions about them."""

    def __init__(self, output: str | list[str]):
        """Parse every IP packet line.

        Lines that are not IP packets, such as ARP, are skipped.

        Args:
            output (str | list[str]): Checked ``tcpdump -nn -r`` output.

        Raises:
            ValueError: If an address or port cannot be read.
        """
        self.packets = []
        for line in String.normalize_command_output(output).splitlines():
            match = PACKET_LINE.match(line.strip())
            if match:
                self.packets.append(self._build_packet(match[1], match[2], match[3], match[4]))

    @staticmethod
    def _build_packet(label: str, source: str, destination: str, info: str) -> TcpdumpPacket:
        """Build a packet from the parts of one line.

        Args:
            label (str): IP or IP6.
            source (str): Source token, with a port when the protocol has one.
            destination (str): Destination token, with a port when the protocol has one.
            info (str): Text after the destination.

        Returns:
            TcpdumpPacket: The parsed packet.
        """
        spi = None
        esp = ESP_INFO.match(info)
        if esp:
            protocol = "udp-encap-esp" if esp[1] else "esp"
            spi = int(esp[2], 16)
        elif info.startswith("Flags ["):
            protocol = "tcp"
        elif info.startswith("UDP,"):
            protocol = "udp"
        else:
            protocol = "other"
        has_ports = protocol in ("udp-encap-esp", "tcp", "udp")
        source_address, source_port = TcpdumpOutput._split_address(source, has_ports)
        destination_address, destination_port = TcpdumpOutput._split_address(destination, has_ports)
        return TcpdumpPacket(6 if label == "IP6" else 4, source_address, destination_address, protocol, source_port, destination_port, spi)

    @staticmethod
    def _split_address(token: str, has_port: bool) -> tuple[str, int | None]:
        """Separate an address from its port.

        Args:
            token (str): Address, followed by a dot and the port when has_port is set.
            has_port (bool): Whether the protocol of the packet prints ports.

        Returns:
            tuple[str, int | None]: Normalized address and port.
        """
        port = None
        if has_port:
            token, port_text = token.rsplit(".", 1)
            port = int(port_text)
        return str(ipaddress.ip_address(token)), port

    def get_packets(self) -> list[TcpdumpPacket]:
        """Return every IP packet of the capture.

        Returns:
            list[TcpdumpPacket]: Packets in capture order.
        """
        return list(self.packets)

    def get_esp_packets(self, source: str, destination: str, spis: list[int] | None = None) -> list[TcpdumpPacket]:
        """Return the ESP packets sent from one host to another.

        Args:
            source (str): Outer source address.
            destination (str): Outer destination address.
            spis (list[int] | None): Keep only these SPIs; None keeps every SPI.

        Returns:
            list[TcpdumpPacket]: Matching ESP packets in capture order.
        """
        source, destination = str(ipaddress.ip_address(source)), str(ipaddress.ip_address(destination))
        return [packet for packet in self.packets if packet.is_esp() and packet.get_source() == source and packet.get_destination() == destination and (spis is None or packet.get_spi() in spis)]

    def get_flow_packets(self, client_address: str, server_address: str, protocol: str, port: int) -> list[TcpdumpPacket]:
        """Return the packets of one TCP or UDP flow, in both directions.

        Args:
            client_address (str): Client pod address.
            server_address (str): Server pod address.
            protocol (str): tcp or udp.
            port (int): Server port.

        Returns:
            list[TcpdumpPacket]: Packets from the client to the server port, then the replies.
        """
        client, server = str(ipaddress.ip_address(client_address)), str(ipaddress.ip_address(server_address))
        forward = [packet for packet in self.packets if packet.get_protocol() == protocol and packet.get_source() == client and packet.get_destination() == server and packet.get_destination_port() == port]
        replies = [packet for packet in self.packets if packet.get_protocol() == protocol and packet.get_source() == server and packet.get_destination() == client and packet.get_source_port() == port]
        return forward + replies

    def __str__(self) -> str:
        """Describe the capture for logs.

        Returns:
            str: Number of IP packets read.
        """
        return f"{len(self.packets)} IP packets"
