"""Evidence of what one capture on the cluster-host interface saw of a flow."""

from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState


class IPsecPolicyWireEvidence:
    """Count the ESP packets of the selected tunnels and the cleartext packets of a flow."""

    def __init__(self, interface: str, packet_count: int, selected_esp_count: int, other_esp_count: int, flow_packet_count: int, kernel_before: dict[int, IPsecXfrmState] | None = None, kernel_after: dict[int, IPsecXfrmState] | None = None, capture_summary: str = ""):
        """Capture one observation of what the client emitted.

        Args:
            interface (str): Interface the capture ran on.
            packet_count (int): Egress IP packets the capture holds.
            selected_esp_count (int): ESP packets the client sent to the server host that carry a selected SPI.
            other_esp_count (int): ESP packets the client sent to the server host that carry another SPI.
            flow_packet_count (int): Cleartext TCP or UDP packets the client sent for the observed flow.
            kernel_before (dict[int, IPsecXfrmState] | None): Client kernel states of the selected SPIs right before the capture, for diagnosis.
            kernel_after (dict[int, IPsecXfrmState] | None): The same states right after the capture, for diagnosis.
            capture_summary (str): Packet counts tcpdump printed when it stopped, for diagnosis.
        """
        self.interface = interface
        self.packet_count = packet_count
        self.selected_esp_count = selected_esp_count
        self.other_esp_count = other_esp_count
        self.flow_packet_count = flow_packet_count
        self.kernel_before = kernel_before or {}
        self.kernel_after = kernel_after or {}
        self.capture_summary = capture_summary

    def get_interface(self) -> str:
        """Return the interface the capture ran on.

        Returns:
            str: Interface name.
        """
        return self.interface

    def get_packet_count(self) -> int:
        """Return the number of IP packets the capture holds.

        Returns:
            int: Packets in the capture.
        """
        return self.packet_count

    def get_selected_esp_count(self) -> int:
        """Return the ESP packets that carried a selected SPI.

        Returns:
            int: Packets from the client host to the server host with a selected SPI.
        """
        return self.selected_esp_count

    def get_other_esp_count(self) -> int:
        """Return the ESP packets that carried another SPI.

        Returns:
            int: Packets from the client host to the server host with an unselected SPI.
        """
        return self.other_esp_count

    def get_flow_packet_count(self) -> int:
        """Return the cleartext packets of the observed flow.

        Returns:
            int: Packets whose pod addresses and server port are those of the flow.
        """
        return self.flow_packet_count

    def __str__(self) -> str:
        """Describe the evidence for logs.

        Returns:
            str: Human-readable evidence summary.
        """
        kernel = {f"0x{spi:08x}": f"{self.kernel_before[spi].get_packet_count()}->{self.kernel_after[spi].get_packet_count()}" for spi in self.kernel_before if spi in self.kernel_after}
        return f"interface={self.interface} packets={self.packet_count} selected_esp={self.selected_esp_count} other_esp={self.other_esp_count} cleartext_flow={self.flow_packet_count} kernel_packets_out={kernel} tcpdump=[{self.capture_summary}]"
