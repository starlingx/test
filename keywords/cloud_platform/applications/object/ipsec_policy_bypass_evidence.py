"""Evidence that a control flow worked without using the selected policy tunnel."""

import copy

from keywords.cloud_platform.applications.object.ipsec_policy_traffic_output import IPsecPolicyTrafficOutput
from keywords.cloud_platform.security.objects.ipsec_policy_flow import IPsecPolicyFlow
from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState


class IPsecPolicyBypassEvidence:
    """Capture a working control flow and the selected tunnel kernel states around it."""

    def __init__(self, traffic: IPsecPolicyTrafficOutput, flow: IPsecPolicyFlow, matching_tunnels: list, client_before: dict[int, IPsecXfrmState], client_after: dict[int, IPsecXfrmState], server_before: dict[int, IPsecXfrmState], server_after: dict[int, IPsecXfrmState]):
        """Capture one control-flow observation.

        Args:
            traffic (IPsecPolicyTrafficOutput): Checked fresh response of the control flow.
            flow (IPsecPolicyFlow): Hosts, pod addresses, protocol and port of the control flow.
            matching_tunnels (list): Installed policy tunnels that cover the control flow.
            client_before (dict[int, IPsecXfrmState]): Selected tunnel kernel states on the client before the control traffic.
            client_after (dict[int, IPsecXfrmState]): Selected tunnel kernel states on the client after the control traffic.
            server_before (dict[int, IPsecXfrmState]): Selected tunnel kernel states on the server before the control traffic.
            server_after (dict[int, IPsecXfrmState]): Selected tunnel kernel states on the server after the control traffic.
        """
        self.traffic = traffic
        self.flow = flow
        self.matching_tunnels = list(matching_tunnels)
        self.client_before = copy.deepcopy(client_before)
        self.client_after = copy.deepcopy(client_after)
        self.server_before = copy.deepcopy(server_before)
        self.server_after = copy.deepcopy(server_after)

    def get_traffic(self) -> IPsecPolicyTrafficOutput:
        """Return the checked control response.

        Returns:
            IPsecPolicyTrafficOutput: Fresh response evidence.
        """
        return self.traffic

    def get_flow(self) -> IPsecPolicyFlow:
        """Return the control flow.

        Returns:
            IPsecPolicyFlow: Hosts, pod addresses, protocol and port of the control flow.
        """
        return self.flow

    def get_matching_tunnels(self) -> list:
        """Return installed policy tunnels that cover the control flow.

        Returns:
            list: CHILD_SA identities; empty when the flow is not selected.
        """
        return list(self.matching_tunnels)

    def get_client_before(self) -> dict[int, IPsecXfrmState]:
        """Return selected tunnel kernel states on the client before the control traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.client_before)

    def get_client_after(self) -> dict[int, IPsecXfrmState]:
        """Return selected tunnel kernel states on the client after the control traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.client_after)

    def get_server_before(self) -> dict[int, IPsecXfrmState]:
        """Return selected tunnel kernel states on the server before the control traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.server_before)

    def get_server_after(self) -> dict[int, IPsecXfrmState]:
        """Return selected tunnel kernel states on the server after the control traffic.

        Returns:
            dict[int, IPsecXfrmState]: Kernel states by SPI.
        """
        return copy.deepcopy(self.server_after)

    def __str__(self) -> str:
        """Describe the evidence for logs.

        Returns:
            str: Human-readable evidence summary.
        """
        return f"flow={self.flow} matching_tunnels={self.matching_tunnels} client={self.client_before}->{self.client_after} server={self.server_before}->{self.server_after}"
