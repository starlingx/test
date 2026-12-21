"""Owned cross-node traffic fixtures for policy CHILD_SA consumers."""

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from shlex import quote
from string import Template
from uuid import uuid4

import yaml

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from framework.validation.validation_response import ValidationResponse
from keywords.cloud_platform.applications.ipsec_policy_keywords import IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import OWNER_LABEL, IPsecPolicyStateKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_evidence import IPsecPolicyTrafficEvidence
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_output import IPsecPolicyTrafficOutput
from keywords.cloud_platform.security.objects.ipsec_policy_flow import IPsecPolicyFlow
from keywords.k8s.get_resource.kubectl_get_resource_keywords import KubectlGetResourceKeywords
from keywords.k8s.get_resource.object.endpoint_slice_list_output import EndpointSliceListOutput
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.pods.kubectl_exec_in_pods_keywords import KubectlExecInPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords
from keywords.k8s.pods.object.pod_json_output import PodJsonOutput
from keywords.linux.hostname_keywords import HostnameKeywords

ENDPOINT_TIMEOUT = 120
TUNNEL_TIMEOUT = 120
COUNTER_TIMEOUT = 30
POLL_INTERVAL = 2
WORKLOAD_LIFETIME = 3600


class IPsecPolicyTrafficKeywords(K8sBaseKeyword):
    """Place explicitly selected clients and servers and verify bounded traffic."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str | None = None):
        """Compose traffic operations with an independently owned recovery state.

        Args:
            ssh_connection (SSHConnection): Controller connection.
            kubeconfig_path (str | None): Optional kubeconfig path.
        """
        super().__init__(ssh_connection, kubeconfig_path)
        self.state = IPsecPolicyStateKeywords(ssh_connection, kubeconfig_path)
        self.policy_keywords = IPsecPolicyKeywords(ssh_connection, kubeconfig_path)
        self.traffic_input = None
        self.cluster_addresses = None

    def get_state_keywords(self) -> IPsecPolicyStateKeywords:
        """Return this fixture's lifecycle operations without a second state.

        Returns:
            IPsecPolicyStateKeywords: The shared fixture lifecycle keyword.
        """
        return self.state

    def capture_state(self, addfinalizer: Callable, exclusive: bool = False) -> None:
        """Capture this fixture's baseline before creating traffic resources.

        Args:
            addfinalizer (Callable): Recovery registration function.
            exclusive (bool): Explicit exclusive disposable-lab assignment.
        """
        self.state.capture_state(addfinalizer, exclusive)

    def create_traffic_fixture(self, traffic_input: IPsecPolicyTrafficInput) -> None:
        """Create owned server/client resources for an explicit scenario input.

        Call capture_state first to register partial-setup recovery.

        Args:
            traffic_input (IPsecPolicyTrafficInput): Image, topology and flow input.
        """
        self.begin_fixture(traffic_input)
        self.create_workloads()
        self.create_service()

    def begin_fixture(self, traffic_input: IPsecPolicyTrafficInput) -> None:
        """Validate and record a scenario input without creating any resource.

        Call capture_state first. A policy may be created after this call and before
        the workloads or the Service exist.

        Args:
            traffic_input (IPsecPolicyTrafficInput): Image, topology and flow input.
        """
        image = traffic_input.get_image()
        client_node = traffic_input.get_client_node()
        server_node = traffic_input.get_server_node()
        protocol = traffic_input.get_protocol()
        port = traffic_input.get_port()
        family = traffic_input.get_family()
        same_node = traffic_input.get_same_node()

        if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", image):
            raise KeywordException("Configure an immutable Python-capable traffic image")
        if protocol not in ("tcp", "udp") or type(port) is not int or not 1 <= port <= 65535:
            raise KeywordException("Configure TCP/UDP and a valid traffic port")
        addresses = self.policy_keywords.get_eligible_nodes(family)
        if client_node not in addresses.get_node_names() or server_node not in addresses.get_node_names() or (client_node == server_node) != same_node:
            raise KeywordException("Requested node placement does not match eligible topology")
        listeners = traffic_input.get_additional_listeners()
        flows = [(protocol, port)] + listeners
        if any(listener_protocol not in ("tcp", "udp") or type(listener_port) is not int or not 1 <= listener_port <= 65535 for listener_protocol, listener_port in listeners) or len(set(flows)) != len(flows):
            raise KeywordException("Additional listeners must be distinct valid TCP/UDP ports")
        if self.traffic_input is not None:
            raise KeywordException("Use a separate fixture for each traffic scenario")
        self.traffic_input = traffic_input
        self.cluster_addresses = addresses

    def create_workloads(self) -> None:
        """Create the owned namespace, probe script, server and client, and wait until they are ready."""
        run_id = self.state.get_run_id()
        self.state.apply_owned_resource({"apiVersion": "v1", "kind": "Namespace", "metadata": self._get_metadata(run_id, False)})
        script = Path(__file__).with_name("resources").joinpath("ipsec_policy_traffic.py").read_text()
        self.state.apply_owned_resource({"apiVersion": "v1", "kind": "ConfigMap", "metadata": self._get_metadata(f"{run_id}-script"), "data": {"traffic.py": script}})
        for role in ("server", "client"):
            self.state.apply_owned_resource(self._build_pod_manifest(role))
        KubectlWaitPodKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path()).wait_for_pods_ready(quote(f"{OWNER_LABEL}={run_id}"), quote(run_id))

    def create_service(self) -> str:
        """Create the owned Service and wait for its ready endpoint.

        Returns:
            str: Server pod IP published as the Service endpoint.
        """
        self.state.apply_owned_resource(self._build_service_manifest())
        return self.wait_for_endpoint()

    def delete_service(self) -> None:
        """Delete the owned Service, which removes its endpoints, and keep the workloads."""
        self.state.delete_owned_resource(self._build_service_manifest())

    def recreate_server(self) -> None:
        """Replace the server pod with a new one, which gets a new IP, and wait until it is ready."""
        run_id = self.state.get_run_id()
        manifest = self._build_pod_manifest("server")
        self.state.delete_owned_resource(manifest)
        self.state.apply_owned_resource(manifest)
        KubectlWaitPodKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path()).wait_for_pods_ready(quote(f"{OWNER_LABEL}={run_id}"), quote(run_id))

    def _build_pod_manifest(self, role: str) -> dict:
        """Render the owned server or client pod of this scenario.

        Args:
            role (str): server or client.

        Returns:
            dict: Pod manifest pinned to the role's node.
        """
        run_id = self.state.get_run_id()
        image = self.traffic_input.get_image()
        protocol = self.traffic_input.get_protocol()
        port = self.traffic_input.get_port()
        family = self.traffic_input.get_family()
        node = self.traffic_input.get_server_node() if role == "server" else self.traffic_input.get_client_node()
        command = ["python3", "/probe/traffic.py", "server", "--family", str(family), "--protocol", protocol, "--port", str(port), "--identity", run_id] if role == "server" else ["python3", "-c", f"import time; time.sleep({WORKLOAD_LIFETIME})"]
        manifest = self._render_template("ipsec_policy_pod.yaml", metadata=self._get_metadata(f"{run_id}-{role}"), node=node, lifetime=WORKLOAD_LIFETIME, role=role, image=image, command=command, script_name=f"{run_id}-script")
        if role == "server":
            containers = manifest["spec"]["containers"]
            containers[0]["readinessProbe"] = self._build_readiness_probe(protocol, port)
            # Each additional listener runs in its own container of the same pod, so it answers on the
            # same pod address as the scenario's own flow.
            for listener_protocol, listener_port in self.traffic_input.get_additional_listeners():
                container = copy.deepcopy(containers[0])
                container["name"] = f"listener-{listener_protocol}-{listener_port}"
                container["command"] = ["python3", "/probe/traffic.py", "server", "--family", str(family), "--protocol", listener_protocol, "--port", str(listener_port), "--identity", run_id]
                container["readinessProbe"] = self._build_readiness_probe(listener_protocol, listener_port)
                containers.append(container)
        return manifest

    def _build_service_manifest(self) -> dict:
        """Render the owned Service of this scenario.

        Returns:
            dict: Service manifest selecting the server pod.
        """
        run_id = self.state.get_run_id()
        protocol = self.traffic_input.get_protocol()
        return self._render_template("ipsec_policy_service.yaml", metadata=self._get_metadata(self.get_service_name()), family=f"IPv{self.traffic_input.get_family()}", server_name=f"{run_id}-server", protocol=protocol, transport=protocol.upper(), port=self.traffic_input.get_port())

    def _build_readiness_probe(self, protocol: str, port: int) -> dict:
        """Build a readiness probe that sends one request to a local listener of the server pod.

        Args:
            protocol (str): tcp or udp.
            port (int): Listener port.

        Returns:
            dict: Kubernetes readiness probe.
        """
        family = self.traffic_input.get_family()
        probe = ["python3", "/probe/traffic.py", "client", "--family", str(family), "--protocol", protocol, "--port", str(port), "--identity", self.state.get_run_id(), "--address", "::1" if family == 6 else "127.0.0.1", "--nonce", "readiness", "--count", "1", "--timeout", "1"]
        return {"exec": {"command": probe}, "initialDelaySeconds": 1, "periodSeconds": 2, "timeoutSeconds": 2, "failureThreshold": 30}

    def _resolve_flow_port(self, protocol: str | None, port: int | None) -> tuple[str, int]:
        """Return the protocol and port to send to, defaulting to the scenario's own flow.

        Args:
            protocol (str | None): tcp or udp, or None for the scenario's protocol.
            port (int | None): Server port, or None for the scenario's port.

        Returns:
            tuple[str, int]: A protocol and port that the server pod answers on.

        Raises:
            KeywordException: If the server pod does not answer on that protocol and port.
        """
        resolved = (protocol or self.traffic_input.get_protocol(), port or self.traffic_input.get_port())
        if resolved != (self.traffic_input.get_protocol(), self.traffic_input.get_port()) and resolved not in self.traffic_input.get_additional_listeners():
            raise KeywordException(f"The server pod does not listen on {resolved[0]}/{resolved[1]}")
        return resolved

    @staticmethod
    def _render_template(filename: str, **values) -> dict:
        """Render repository-owned YAML with JSON-quoted input values.

        Args:
            filename (str): Repository template basename.
            **values: Typed substitution values.

        Returns:
            dict: Kubernetes resource manifest.
        """
        template = Path(__file__).with_name("resources").joinpath(filename).read_text()
        return yaml.safe_load(Template(template).substitute({key: json.dumps(value) for key, value in values.items()}))

    def _get_metadata(self, name: str, namespaced: bool = True) -> dict:
        """Build owned fixture metadata.

        Args:
            name (str): Run-prefixed resource name.
            namespaced (bool): Whether the resource belongs to the owned namespace.

        Returns:
            dict: Resource metadata.
        """
        metadata = {"name": name, "labels": {OWNER_LABEL: self.state.get_run_id(), "app": name}}
        if namespaced:
            metadata["namespace"] = self.state.get_run_id()
        return metadata

    def get_service_name(self) -> str:
        """Return the name of this scenario's Service, which exists only once created.

        Returns:
            str: Owned Service name.
        """
        return f"{self.state.get_run_id()}-service"

    def get_policy_name(self) -> str:
        """Return the name of this scenario's policy resource.

        Returns:
            str: Owned policy name.
        """
        return f"{self.state.get_run_id()}-policy"

    def get_endpoint_selector(self, address: str) -> str:
        """Return the selector the operator publishes for an endpoint of this scenario.

        Args:
            address (str): Server pod IP.

        Returns:
            str: Selector such as 10.1.2.3[tcp/18080].
        """
        return f"{address}[{self.traffic_input.get_protocol()}/{self.traffic_input.get_port()}]"

    def create_service_policy(self) -> None:
        """Create a policy targeting only this run's service and selected port."""
        self.state.apply_owned_resource(self._build_policy_manifest(f"{self.traffic_input.get_protocol()}/{self.traffic_input.get_port()}", "policy", self.get_service_name()))

    def apply_service_policy_with_error(self, ports: str, suffix: str, service: str) -> str:
        """Apply an owned policy request and return the admission outcome instead of raising.

        Reusing a suffix updates that owned policy; a new suffix creates another.

        Args:
            ports (str): Policy serviceports value, for example "tcp/18080".
            suffix (str): Owned policy name suffix.
            service (str): Target Service name in the owned namespace.

        Returns:
            str: Output message from kubectl apply.
        """
        return self.state.apply_owned_resource_with_error(self._build_policy_manifest(ports, suffix, service))

    def _build_policy_manifest(self, ports: str, suffix: str, service: str) -> dict:
        """Render an owned cluster-scoped policy manifest.

        Args:
            ports (str): Policy serviceports value.
            suffix (str): Owned policy name suffix.
            service (str): Target Service name in the owned namespace.

        Returns:
            dict: IPsecPolicy resource manifest.
        """
        run_id = self.state.get_run_id()
        return self._render_template("ipsec_policy_policy.yaml", metadata=self._get_metadata(f"{run_id}-{suffix}", False), name=run_id, service=service, namespace=run_id, ports=ports)

    def wait_for_endpoint(self, timeout: int = ENDPOINT_TIMEOUT) -> str:
        """Resolve one current ready service endpoint with independent pod identity.

        Args:
            timeout (int): Maximum endpoint publication wait.

        Returns:
            str: Verified server pod IP.
        """
        reader = KubectlGetResourceKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path())

        def observe_endpoint() -> ValidationResponse:
            """Read fresh server and EndpointSlices for the exact owned service.

            Returns:
                ValidationResponse: Endpoint evidence or a pending observation.
            """
            server = PodJsonOutput(reader.get_resource_field("pod", quote(f"{self.state.get_run_id()}-server"), "{@}", quote(self.state.get_run_id())))
            if server.get_node_name() != self.traffic_input.get_server_node():
                raise KeywordException("Server was placed on the wrong node")
            slices = EndpointSliceListOutput(reader.get_resource_field("endpointslices", "", "{@}", quote(self.state.get_run_id())))
            address = slices.get_ready_endpoint_address(f"{self.state.get_run_id()}-service", server, self.traffic_input.get_port(), self.traffic_input.get_protocol(), self.traffic_input.get_family())
            return ValidationResponse(address is not None, address)

        return validate_equals_with_retry(observe_endpoint, True, "Owned service endpoint matches server pod", timeout=timeout, polling_sleep_time=POLL_INTERVAL)

    def send_traffic(self, count: int = 3, protocol: str | None = None, port: int | None = None) -> IPsecPolicyTrafficOutput:
        """Send bounded requests and reject stale, empty or wrong-peer responses.

        Args:
            count (int): Request count, between one and twenty.
            protocol (str | None): Protocol of an additional listener, or None for the scenario's protocol.
            port (int | None): Port of an additional listener, or None for the scenario's port.

        Returns:
            IPsecPolicyTrafficOutput: Verified per-run traffic response.
        """
        if type(count) is not int or not 1 <= count <= 20:
            raise KeywordException("Traffic count must be between one and twenty")
        protocol, port = self._resolve_flow_port(protocol, port)
        address = self.wait_for_endpoint()
        nonce = uuid4().hex
        expected = {"nonce": nonce, "server": self.state.get_run_id(), "protocol": protocol, "port": port, "count": count, "address": address}
        command = f"python3 /probe/traffic.py client --family {self.traffic_input.get_family()} --protocol {protocol} --port {port} --identity {quote(self.state.get_run_id())} --address {quote(address)} --nonce {nonce} --count {count}"
        output = KubectlExecInPodsKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path()).run_pod_exec_cmd(quote(f"{self.state.get_run_id()}-client"), command, options=f"-n {quote(self.state.get_run_id())} -c client")
        return IPsecPolicyTrafficOutput(output, expected)

    def get_flow(self, protocol: str | None = None, port: int | None = None) -> IPsecPolicyFlow:
        """Resolve the independently observed flow between the client and server pods.

        Args:
            protocol (str | None): Protocol of an additional listener, or None for the scenario's protocol.
            port (int | None): Port of an additional listener, or None for the scenario's port.

        Returns:
            IPsecPolicyFlow: Hosts, pod addresses, protocol and port of the flow.
        """
        protocol, port = self._resolve_flow_port(protocol, port)
        destination = self.wait_for_endpoint()
        reader = KubectlGetResourceKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path())
        client = PodJsonOutput(reader.get_resource_field("pod", quote(f"{self.state.get_run_id()}-client"), "{@}", quote(self.state.get_run_id())))
        if client.get_node_name() != self.traffic_input.get_client_node():
            raise KeywordException("Client was placed on the wrong node")
        sources = client.get_pod_ips(self.traffic_input.get_family())
        if len(sources) != 1:
            raise KeywordException("Client lacks an unambiguous address for the requested family")
        return IPsecPolicyFlow(self.cluster_addresses.get_address(self.traffic_input.get_client_node()), self.cluster_addresses.get_address(self.traffic_input.get_server_node()), sources[0], destination, protocol, port)

    def verify_policy_traffic(self, client_connection: SSHConnection) -> IPsecPolicyTrafficEvidence:
        """Require fresh traffic and increasing counters on the exact policy tunnel.

        Args:
            client_connection (SSHConnection): Explicit connection to the client node.

        Returns:
            IPsecPolicyTrafficEvidence: Traffic and matched tunnel evidence.
        """
        if self.traffic_input.get_same_node():
            raise KeywordException("Same-node traffic is not cross-node tunnel proof")
        if HostnameKeywords(client_connection).get_hostname() != self.traffic_input.get_client_node():
            raise KeywordException("SA reader is connected to the wrong node")
        flow = self.get_flow()
        # Establish the tunnel before taking a counter baseline. Subsequent traffic
        # must advance that exact association; rekey requires a fresh observation.
        self.send_traffic()

        def observe_tunnels() -> ValidationResponse:
            """Read matching installed policy tunnels after asynchronous reconciliation.

            Returns:
                ValidationResponse: Nonempty tunnel evidence or pending state.
            """
            counters = {sa.get_identity(): sa.get_counters() for sa in self.policy_keywords.read_policy_security_associations(client_connection).get_installed_tunnels() if sa.matches(flow)}
            return ValidationResponse(bool(counters), counters)

        before = validate_equals_with_retry(observe_tunnels, True, "Installed policy tunnel matches independent flow", timeout=TUNNEL_TIMEOUT, polling_sleep_time=POLL_INTERVAL)
        result = self.send_traffic()

        def observe_counter_progress() -> ValidationResponse:
            """Require fresh outbound counters on a baseline association.

            Returns:
                ValidationResponse: Fresh traffic and matching tunnel counters.
            """
            after = observe_tunnels().get_value_to_return()
            # Ingress/egress policies can use distinct CHILD_SAs. Only outbound
            # counters belong to this egress assertion; echo verifies the response.
            advanced = [identity for identity in before.keys() & after.keys() if all(after[identity][key] > before[identity][key] for key in ("bytes-out", "packets-out"))]
            return ValidationResponse(bool(advanced), IPsecPolicyTrafficEvidence(result, advanced, before, after))

        return validate_equals_with_retry(observe_counter_progress, True, "Policy egress counters advanced without rekey", timeout=COUNTER_TIMEOUT, polling_sleep_time=POLL_INTERVAL)
