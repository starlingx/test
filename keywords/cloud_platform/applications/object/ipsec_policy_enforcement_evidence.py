"""Evidence that a selected flow used its policy tunnel in the kernel on both hosts."""

import copy

from keywords.cloud_platform.applications.object.ipsec_policy_traffic_evidence import IPsecPolicyTrafficEvidence
from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState


class IPsecPolicyEnforcementEvidence:
    """Correlate policy CHILD_SA evidence with kernel counters on the client and server hosts."""

    def __init__(self, tunnel: IPsecPolicyTrafficEvidence, spis: list[int], client_before: dict[int, IPsecXfrmState], client_after: dict[int, IPsecXfrmState], server_before: dict[int, IPsecXfrmState], server_after: dict[int, IPsecXfrmState]):
        """Capture one selected-flow observation.

        Args:
            tunnel (IPsecPolicyTrafficEvidence): Fresh response and matched CHILD_SA counters.
            spis (list[int]): Outbound SPIs of the matched CHILD_SAs.
            client_before (dict[int, IPsecXfrmState]): Client kernel states by SPI before the traffic.
            client_after (dict[int, IPsecXfrmState]): Client kernel states by SPI after the traffic.
            server_before (dict[int, IPsecXfrmState]): Server kernel states by SPI before the traffic.
            server_after (dict[int, IPsecXfrmState]): Server kernel states by SPI after the traffic.
        """
        self.tunnel = tunnel
        self.spis = list(spis)
        self.client_before = copy.deepcopy(client_before)
        self.client_after = copy.deepcopy(client_after)
        self.server_before = copy.deepcopy(server_before)
        self.server_after = copy.deepcopy(server_after)

    def get_tunnel(self) -> IPsecPolicyTrafficEvidence:
        """Return the fresh response and matched CHILD_SA evidence.

        Returns:
            IPsecPolicyTrafficEvidence: Traffic and CHILD_SA evidence.
        """
        return self.tunnel

    def get_spis(self) -> list[int]:
        """Return the outbound SPIs of the matched CHILD_SAs.

        Returns:
            list[int]: Security parameter indexes of the selected tunnels.
        """
        return list(self.spis)

    def get_client_before(self) -> dict[int, IPsecXfrmState]:
        """Return client kernel states before the traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.client_before)

    def get_client_after(self) -> dict[int, IPsecXfrmState]:
        """Return client kernel states after the traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.client_after)

    def get_server_before(self) -> dict[int, IPsecXfrmState]:
        """Return server kernel states before the traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.server_before)

    def get_server_after(self) -> dict[int, IPsecXfrmState]:
        """Return server kernel states after the traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.server_after)

    def __str__(self) -> str:
        """Describe the evidence for logs.

        Returns:
            str: Human-readable evidence summary.
        """
        spis = ", ".join(f"0x{spi:08x}" for spi in self.spis)
        return f"spis=[{spis}] client={self.client_before}->{self.client_after} server={self.server_before}->{self.server_after}"
