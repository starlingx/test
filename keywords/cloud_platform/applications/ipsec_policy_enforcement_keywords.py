"""Reusable fresh-policy assertions for policy-selected and bypassed traffic."""

import ipaddress
from collections.abc import Callable

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from framework.validation.validation_response import ValidationResponse
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME, IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_scenario import IPsecPolicyScenario
from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import COUNTER_TIMEOUT, POLL_INTERVAL, IPsecPolicyTrafficKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_bypass_evidence import IPsecPolicyBypassEvidence
from keywords.cloud_platform.applications.object.ipsec_policy_enforcement_evidence import IPsecPolicyEnforcementEvidence
from keywords.cloud_platform.applications.object.ipsec_policy_selector_output import IPsecPolicySelectorOutput
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.applications.object.ipsec_policy_wire_evidence import IPsecPolicyWireEvidence
from keywords.cloud_platform.security.ipsec_xfrm_keywords import IPsecXfrmKeywords
from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState
from keywords.k8s.daemonsets.kubectl_get_daemonsets_keywords import KubectlGetDaemonsetsKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.linux.ip.ip_route_keywords import IPRouteKeywords
from keywords.linux.tcpdump.tcpdump_keywords import TcpdumpKeywords

CAPTURE_DIR = "/tmp"
SELECTOR_TIMEOUT = 180


class IPsecPolicyEnforcementKeywords(BaseKeyword):
    """Create owned traffic scenarios and prove which tunnel carried which flow."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str | None = None):
        """Compose policy readers and kernel state readers.

        Args:
            ssh_connection (SSHConnection): Active controller connection.
            kubeconfig_path (str | None): Optional kubeconfig path.
        """
        self.ssh_connection = ssh_connection
        self.kubeconfig_path = kubeconfig_path
        self.policy_keywords = IPsecPolicyKeywords(ssh_connection, kubeconfig_path)
        self.xfrm_keywords = IPsecXfrmKeywords()

    def get_cluster_host_family(self) -> int:
        """Return the primary IP family of the cluster-host network of the policy nodes.

        The policy tunnels use the cluster-host addresses of the nodes, which are
        their Kubernetes InternalIPs, so this family, not the family of the OAM
        network, decides which tunnels a flow uses. The first InternalIP of a node
        is its primary cluster-host address, so on a dual-stack lab the primary
        family is returned.

        Returns:
            int: 4 or 6.
        """
        eligible = set(KubectlGetDaemonsetsKeywords(self.ssh_connection, self.kubeconfig_path).get_daemonset_workload(APPLICATION_NAME).get_eligible_nodes())
        nodes = [node for node in KubectlNodesKeywords(self.ssh_connection, self.kubeconfig_path).get_nodes_allocatable_resources().get_node_objects() if node.get_name() in eligible]
        if not nodes or len(nodes) != len(eligible):
            raise KeywordException(f"Could not read every policy node: eligible {sorted(eligible)}, read {sorted(node.get_name() for node in nodes)}")
        if not all(node.get_internal_ips() for node in nodes):
            raise KeywordException("A policy node has no InternalIP")
        families = {node.get_name(): ipaddress.ip_address(node.get_internal_ips()[0]).version for node in nodes}
        if len(set(families.values())) != 1:
            raise KeywordException(f"The policy nodes disagree on the primary cluster-host IP family: {families}")
        return next(iter(families.values()))

    def create_scenario(self, addfinalizer: Callable, traffic_input: IPsecPolicyTrafficInput, with_policy: bool, exclusive: bool) -> IPsecPolicyScenario:
        """Create an owned traffic fixture, optionally selecting its Service by policy.

        Recovery is registered before any resource is created. Each scenario owns
        a separate fixture, so any number can coexist in one test.

        Args:
            addfinalizer (Callable): Pytest finalizer registration function.
            traffic_input (IPsecPolicyTrafficInput): Image, placement and flow of the scenario.
            with_policy (bool): Whether to create a policy for the scenario's Service.
            exclusive (bool): Whether the caller holds the lab exclusively, which lets the cleanup delete the
                last policy of the lab.

        Returns:
            IPsecPolicyScenario: Scenario holding the fixture and its cleanup.
        """
        scenario = IPsecPolicyScenario(IPsecPolicyTrafficKeywords(self.ssh_connection, self.kubeconfig_path))
        addfinalizer(lambda: self.restore_scenario(scenario))
        traffic = scenario.get_traffic()
        traffic.capture_state(scenario.get_pending_cleanup().append, exclusive=exclusive)
        traffic.create_traffic_fixture(traffic_input)
        if with_policy:
            traffic.create_service_policy()
        return scenario

    def create_deferred_scenario(self, addfinalizer: Callable, traffic_input: IPsecPolicyTrafficInput, exclusive: bool) -> IPsecPolicyScenario:
        """Create a policy for a Service that does not exist yet.

        Only the policy is created. The workloads and the Service follow with bind_service.
        Recovery is registered before any resource is created.

        Args:
            addfinalizer (Callable): Pytest finalizer registration function.
            traffic_input (IPsecPolicyTrafficInput): Image, placement and flow of the scenario.
            exclusive (bool): Whether the caller holds the lab exclusively, which lets the cleanup delete the
                last policy of the lab.

        Returns:
            IPsecPolicyScenario: Scenario holding the fixture and its cleanup.
        """
        scenario = IPsecPolicyScenario(IPsecPolicyTrafficKeywords(self.ssh_connection, self.kubeconfig_path))
        addfinalizer(lambda: self.restore_scenario(scenario))
        traffic = scenario.get_traffic()
        traffic.capture_state(scenario.get_pending_cleanup().append, exclusive=exclusive)
        traffic.begin_fixture(traffic_input)
        traffic.create_service_policy()
        return scenario

    def bind_service(self, scenario: IPsecPolicyScenario) -> str:
        """Create the workloads and the Service that an existing policy selects.

        Args:
            scenario (IPsecPolicyScenario): Scenario made by create_deferred_scenario.

        Returns:
            str: Server pod IP published as the Service endpoint.
        """
        traffic = scenario.get_traffic()
        traffic.create_workloads()
        return traffic.create_service()

    def wait_for_selectors(self, scenario: IPsecPolicyScenario, node_connections: dict[str, SSHConnection], present: list[str], absent: list[str]) -> dict[str, IPsecPolicySelectorOutput]:
        """Wait until every node publishes all the expected endpoints of the Service and none of the old ones.

        With present set, the ConfigMap, the generated file and the loaded connections of every
        node must select each of those endpoints. With present empty, no node may have any child of
        the Service. No endpoint in absent may be in any of them.

        Args:
            scenario (IPsecPolicyScenario): Scenario whose Service is observed.
            node_connections (dict[str, SSHConnection]): Connection to each policy node, by node name.
            present (list[str]): Server pod IPs expected in the selectors, or empty for none.
            absent (list[str]): Server pod IPs that must no longer be in the selectors.

        Returns:
            dict[str, IPsecPolicySelectorOutput]: The settled readings of every node.
        """
        traffic = scenario.get_traffic()
        service_name = traffic.get_service_name()
        wanted = [traffic.get_endpoint_selector(address) for address in present]
        old = [traffic.get_endpoint_selector(address) for address in absent]

        def observe_selectors() -> ValidationResponse:
            """Read every node and judge whether the selectors have settled.

            Returns:
                ValidationResponse: Whether all nodes match, with their readings.
            """
            readings = {node: self.policy_keywords.read_policy_selectors(node, connection, service_name) for node, connection in node_connections.items()}
            settled = True
            for reading in readings.values():
                if wanted:
                    settled = settled and all(selector in reading.get_configmap_endpoints() and reading.has_endpoint_in_file(selector) and reading.has_endpoint_loaded(selector) for selector in wanted)
                else:
                    settled = settled and not reading.get_configmap_child_names() and not reading.has_child_in_file() and not reading.has_child_loaded()
                settled = settled and not any(selector in reading.get_configmap_endpoints() or reading.has_endpoint_in_file(selector) or reading.has_endpoint_loaded(selector) for selector in old)
            return ValidationResponse(settled, readings)

        return validate_equals_with_retry(observe_selectors, True, f"Selectors of {service_name} settled on every node", timeout=SELECTOR_TIMEOUT, polling_sleep_time=POLL_INTERVAL)

    def restore_scenario(self, scenario: IPsecPolicyScenario) -> None:
        """Run a scenario's cleanup in reverse order, keeping any step that fails.

        Safe to call repeatedly; only callbacks that have not completed remain.

        Args:
            scenario (IPsecPolicyScenario): Scenario to clean up.
        """
        pending = scenario.get_pending_cleanup()
        if pending:
            get_logger().log_teardown_step("Remove policy traffic scenario resources")
        while pending:
            pending[-1]()
            pending.pop()

    def verify_selected_flow(self, scenario: IPsecPolicyScenario, client_connection: SSHConnection, server_connection: SSHConnection, address: str | None = None) -> IPsecPolicyEnforcementEvidence:
        """Require fresh traffic on a policy tunnel whose kernel counters advance on both hosts.

        The sender's outbound SPI is also the receiver's inbound SPI, so one SPI
        selects the tunnel's kernel state on both hosts.

        Args:
            scenario (IPsecPolicyScenario): Cross-node scenario with a policy.
            client_connection (SSHConnection): Connection to the client node.
            server_connection (SSHConnection): Connection to the server node.
            address (str | None): Ready endpoint of a current server pod to send to, or None for the single server pod.

        Returns:
            IPsecPolicyEnforcementEvidence: Response, CHILD_SA and kernel counter evidence.
        """
        traffic = scenario.get_traffic()
        tunnel = traffic.verify_policy_traffic(client_connection, address=address)
        spis = self._get_outbound_spis(client_connection, tunnel.get_associations())
        client_before = self.read_selected_states(client_connection, spis)
        server_before = self.read_selected_states(server_connection, spis)
        traffic.send_traffic(address=address)

        def observe_progress() -> ValidationResponse:
            """Read both hosts until every selected state processed more traffic.

            Returns:
                ValidationResponse: Whether both hosts advanced, with their states.
            """
            client_after = self.read_selected_states(client_connection, spis)
            server_after = self.read_selected_states(server_connection, spis)
            advanced = all(after[spi].get_byte_count() > before[spi].get_byte_count() and after[spi].get_packet_count() > before[spi].get_packet_count() for before, after in ((client_before, client_after), (server_before, server_after)) for spi in spis)
            return ValidationResponse(advanced, {"client": client_after, "server": server_after})

        after = validate_equals_with_retry(observe_progress, True, "Selected tunnel kernel counters advanced on both hosts", timeout=COUNTER_TIMEOUT, polling_sleep_time=POLL_INTERVAL)
        return IPsecPolicyEnforcementEvidence(tunnel, spis, client_before, after["client"], server_before, after["server"])

    def observe_control_flow(self, scenario: IPsecPolicyScenario, selected: IPsecPolicyEnforcementEvidence, client_connection: SSHConnection, server_connection: SSHConnection, protocol: str | None = None, port: int | None = None) -> IPsecPolicyBypassEvidence:
        """Send a control flow and observe the tunnels and the selected tunnel, without judging them.

        The selected tunnel must still be installed, so that an empty match cannot
        come from an empty or stale read. A tunnel covers the flow if its selectors
        include it, even when they are wider than the policy asked for. The caller
        validates that no tunnel covers the flow and that the selected tunnel's
        counters did not change.

        Args:
            scenario (IPsecPolicyScenario): Scenario whose flow is not selected by the tested policy.
            selected (IPsecPolicyEnforcementEvidence): Evidence of the selected tunnel to watch.
            client_connection (SSHConnection): Connection to the control client node.
            server_connection (SSHConnection): Connection to the control server node.
            protocol (str | None): Protocol of an additional listener of the scenario's server, or None for the
                scenario's own flow.
            port (int | None): Port of that listener, or None for the scenario's own flow.

        Returns:
            IPsecPolicyBypassEvidence: Control response, covering tunnels and selected counters.
        """
        traffic = scenario.get_traffic()
        spis = selected.get_spis()
        client_before = self.read_selected_states(client_connection, spis)
        server_before = self.read_selected_states(server_connection, spis)
        response = traffic.send_traffic(protocol=protocol, port=port)
        flow = traffic.get_flow(protocol=protocol, port=port)
        tunnels = self.policy_keywords.read_policy_security_associations(client_connection).get_installed_tunnels()
        installed = {tunnel.get_identity() for tunnel in tunnels}
        missing = [identity for identity in selected.get_tunnel().get_associations() if identity not in installed]
        if missing:
            raise KeywordException(f"The selected policy tunnels {missing} are not installed, so an empty match would prove nothing")
        matching = [tunnel.get_identity() for tunnel in tunnels if tunnel.covers(flow)]
        client_after = self.read_selected_states(client_connection, spis)
        server_after = self.read_selected_states(server_connection, spis)
        return IPsecPolicyBypassEvidence(response, flow, matching, client_before, client_after, server_before, server_after)

    def capture_flow(self, addfinalizer: Callable, scenario: IPsecPolicyScenario, spis: list[int], client_connection: SSHConnection) -> IPsecPolicyWireEvidence:
        """Capture what the client node emits for a scenario's flow while it is sent.

        The capture records only the client's egress on the cluster-host interface,
        so the kernel's decrypted copies of inbound ESP packets, which never cross
        the wire between the hosts, are not counted. It holds the ESP the client
        sends to the server host and the pod packets the client sends in clear,
        which carry the pod addresses, so one capture shows whether the flow left
        encrypted. A capture of an unselected flow, which must leave in clear, is
        the positive control that proves the capture can see cleartext.

        Args:
            addfinalizer (Callable): Pytest finalizer registration function.
            scenario (IPsecPolicyScenario): Cross-node scenario whose flow is sent during the capture.
            spis (list[int]): Outbound SPIs of the selected tunnels.
            client_connection (SSHConnection): Connection to the client node, which also runs the capture.

        Returns:
            IPsecPolicyWireEvidence: Interface, ESP the client sent for the selected tunnels and cleartext the client sent for the flow.

        Raises:
            KeywordException: If the server host is an address of the client host, so no packet leaves it.
        """
        traffic = scenario.get_traffic()
        flow = traffic.get_flow()
        route = IPRouteKeywords(client_connection).get_route(flow.get_server_host())
        if route.is_local():
            raise KeywordException(f"{flow.get_server_host()} is an address of the client host, so there is no wire to capture ({route})")
        interface = route.get_interface()
        capture_path = f"{CAPTURE_DIR}/{traffic.get_state_keywords().get_run_id()}-wire"
        tcpdump = TcpdumpKeywords(client_connection)
        addfinalizer(lambda: self.cleanup_capture(tcpdump, capture_path))
        capture_filter = f"(esp and host {flow.get_client_host()} and host {flow.get_server_host()}) or (host {flow.get_client_address()} and host {flow.get_server_address()})"
        kernel_before = self.read_selected_states(client_connection, spis)
        tcpdump.start_capture(interface, capture_filter, capture_path, direction="out")
        traffic.send_traffic()
        tcpdump.stop_capture(capture_path)
        kernel_after = self.read_selected_states(client_connection, spis)
        output = tcpdump.read_capture(capture_path)
        esp = output.get_esp_packets(flow.get_client_host(), flow.get_server_host())
        selected = output.get_esp_packets(flow.get_client_host(), flow.get_server_host(), spis)
        cleartext = output.get_flow_packets(flow.get_client_address(), flow.get_server_address(), flow.get_protocol(), flow.get_port())
        return IPsecPolicyWireEvidence(interface, len(output.get_packets()), len(selected), len(esp) - len(selected), len(cleartext), kernel_before, kernel_after, tcpdump.read_capture_summary(capture_path))

    def cleanup_capture(self, tcpdump: TcpdumpKeywords, capture_path: str) -> None:
        """Stop a capture and remove its files.

        Args:
            tcpdump (TcpdumpKeywords): Keywords bound to the host that runs the capture.
            capture_path (str): Path prefix of the capture files on that host.
        """
        get_logger().log_teardown_step(f"Remove packet capture {capture_path}")
        tcpdump.cleanup_capture(capture_path)

    def read_selected_states(self, connection: SSHConnection, spis: list[int]) -> dict[int, IPsecXfrmState]:
        """Read the tunnel-mode kernel states carrying exact SPIs.

        Args:
            connection (SSHConnection): Connection to the host to read.
            spis (list[int]): Security parameter indexes to read.

        Returns:
            dict[int, IPsecXfrmState]: Kernel state by SPI.
        """
        states = self.xfrm_keywords.read_states(connection)
        selected = {}
        for spi in spis:
            if not states.has_spi(spi):
                raise KeywordException(f"The selected tunnel state 0x{spi:08x} is missing; it may have been rekeyed or removed")
            state = states.get_state_by_spi(spi)
            if state.get_protocol() != "esp" or state.get_mode() != "tunnel":
                raise KeywordException(f"State 0x{spi:08x} is not an ESP tunnel state: {state}")
            selected[spi] = state
        return selected

    def _get_outbound_spis(self, client_connection: SSHConnection, associations: list) -> list[int]:
        """Resolve the outbound SPIs of matched CHILD_SA identities.

        Args:
            client_connection (SSHConnection): Connection to the client node.
            associations (list): CHILD_SA identities with advancing counters.

        Returns:
            list[int]: Sorted outbound SPIs.
        """
        identities = set(associations)
        tunnels = self.policy_keywords.read_policy_security_associations(client_connection).get_installed_tunnels()
        spis = sorted({tunnel.get_spi_out() for tunnel in tunnels if tunnel.get_identity() in identities})
        if not spis:
            raise KeywordException("The matched policy tunnels are no longer installed")
        return spis
