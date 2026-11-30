"""Policy enforcement and control-flow assertions without controller operations."""

import json
from collections.abc import Callable
from unittest.mock import MagicMock, NonCallableMock, call, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_scenario import IPsecPolicyScenario
from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import IPsecPolicyTrafficKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_enforcement_evidence import IPsecPolicyEnforcementEvidence
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.security.objects.ipsec_policy_flow import IPsecPolicyFlow
from keywords.cloud_platform.security.objects.ipsec_policy_sa_output import IPsecPolicySAOutput
from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState
from keywords.cloud_platform.security.objects.ipsec_xfrm_state_output import IPsecXfrmStateOutput
from keywords.k8s.node.object.kubectl_nodes_json_output import KubectlNodesJSONOutput

MODULE = "keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords"
SA = "list-sa event {k8s-node-node-b {state=ESTABLISHED local-host=192.0.2.1 remote-host=192.0.2.2 child-sas {flow {name=tcp_service uniqueid=1 state=INSTALLED mode=TUNNEL spi-in=c04e51b1 spi-out=c82988c1 local-ts=[10.1.0.0/24[tcp]] remote-ts=[10.2.0.3/32[tcp/18080]] bytes-in=0 packets-in=0 bytes-out=10 packets-out=1}}}}"
SPI = 0xC82988C1
IDENTITY = ("k8s-node-node-b", "tcp_service", "1")
FLOW = IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18080)
OTHER_FLOW = IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.4", "tcp", 18081)


def xfrm(byte_count: int, packet_count: int, mode: str = "tunnel", spi: str = "0xc82988c1") -> IPsecXfrmStateOutput:
    """Build kernel state output for one SPI.

    Args:
        byte_count (int): Byte counter.
        packet_count (int): Packet counter.
        mode (str): Encapsulation mode.
        spi (str): Hexadecimal SPI.

    Returns:
        IPsecXfrmStateOutput: Parsed state.
    """
    return IPsecXfrmStateOutput(f"src 192.0.2.1 dst 192.0.2.2\n\tproto esp spi {spi} reqid 7 mode {mode}\n\tlifetime current:\n\t  {byte_count}(bytes), {packet_count}(packets)\n")


@pytest.fixture
def keyword():
    """Provide enforcement keywords without performing controller operations."""
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch(f"{MODULE}.get_logger"):
        yield IPsecPolicyEnforcementKeywords(connection, "/config")


def counts(state: IPsecXfrmState) -> tuple[int, int]:
    """Return a kernel state's byte and packet counters.

    Args:
        state (IPsecXfrmState): Kernel state.

    Returns:
        tuple[int, int]: Bytes and packets.
    """
    return state.get_byte_count(), state.get_packet_count()


def read_sequence(monkeypatch: pytest.MonkeyPatch, keyword: IPsecPolicyEnforcementKeywords, hosts: dict) -> None:
    """Serve successive kernel reads per connection.

    Args:
        monkeypatch (pytest.MonkeyPatch): Patch registry.
        keyword (IPsecPolicyEnforcementKeywords): Keywords under test.
        hosts (dict): Iterator of kernel outputs by connection.
    """
    monkeypatch.setattr(keyword.xfrm_keywords, "read_states", lambda connection: next(hosts[connection]))


def observe_once(function: Callable, *args: object, **kwargs: object) -> object:
    """Evaluate a polling function once, failing like an expired wait.

    Args:
        function (Callable): Polling function.
        *args (object): Unused wait arguments.
        **kwargs (object): Unused wait arguments.

    Returns:
        object: The value the polling function returns.
    """
    result = function()
    if result.get_value_to_validate() is not True:
        raise KeywordException("Condition not reached in time")
    return result.get_value_to_return()


def scenario_with(traffic: MagicMock) -> IPsecPolicyScenario:
    """Wrap fixture keywords in a scenario.

    Args:
        traffic (MagicMock): Fixture keywords.

    Returns:
        IPsecPolicyScenario: Scenario around the mock.
    """
    return IPsecPolicyScenario(traffic)


def selected_flow_traffic() -> MagicMock:
    """Provide fixture keywords whose policy traffic matched one CHILD_SA.

    Returns:
        MagicMock: Fixture keywords double.
    """
    traffic = MagicMock()
    traffic.verify_policy_traffic.return_value.get_associations.return_value = [IDENTITY]
    return traffic


@pytest.mark.parametrize("server_after,advanced", [((150, 2), True), ((100, 1), False)])
def test_selected_flow_requires_kernel_counters_to_advance_on_both_hosts(monkeypatch, keyword, server_after, advanced):
    """A tunnel that only the client sees advancing is not proof of delivery."""
    client, server = NonCallableMock(), NonCallableMock()
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", lambda connection: IPsecPolicySAOutput(SA))
    read_sequence(monkeypatch, keyword, {client: iter([xfrm(100, 1), xfrm(200, 2)]), server: iter([xfrm(100, 1), xfrm(*server_after)])})
    traffic = selected_flow_traffic()
    with patch(f"{MODULE}.validate_equals_with_retry", side_effect=observe_once):
        if advanced:
            evidence = keyword.verify_selected_flow(scenario_with(traffic), client, server)
            assert evidence.get_spis() == [SPI]
            assert counts(evidence.get_client_before()[SPI]) == (100, 1)
            assert counts(evidence.get_client_after()[SPI]) == (200, 2)
            assert counts(evidence.get_server_after()[SPI]) == (150, 2)
            assert evidence.get_tunnel() is traffic.verify_policy_traffic.return_value
        else:
            with pytest.raises(KeywordException, match="not reached"):
                keyword.verify_selected_flow(scenario_with(traffic), client, server)
    traffic.verify_policy_traffic.assert_called_once_with(client)
    traffic.send_traffic.assert_called_once_with()


def test_selected_flow_requires_the_matched_tunnels_to_remain_installed(monkeypatch, keyword):
    """Evidence naming a tunnel that is gone cannot select a kernel state."""
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", lambda connection: IPsecPolicySAOutput(SA.replace("uniqueid=1", "uniqueid=2")))
    with pytest.raises(KeywordException, match="no longer installed"):
        keyword.verify_selected_flow(scenario_with(selected_flow_traffic()), NonCallableMock(), NonCallableMock())


@pytest.mark.parametrize("states,message", [(IPsecXfrmStateOutput(""), "missing"), (xfrm(1, 1, spi="0x01020304"), "missing"), (xfrm(1, 1, mode="transport"), "not an ESP tunnel state")])
def test_kernel_counters_reject_missing_or_non_tunnel_state(monkeypatch, keyword, states, message):
    """Empty output, another SPI and host-to-host transport state prove nothing."""
    connection = NonCallableMock()
    read_sequence(monkeypatch, keyword, {connection: iter([states])})
    with pytest.raises(KeywordException, match=message):
        keyword.read_selected_states(connection, [SPI])


def selected_evidence() -> IPsecPolicyEnforcementEvidence:
    """Build selected-flow evidence naming the installed tunnel.

    Returns:
        IPsecPolicyEnforcementEvidence: Evidence whose tunnel advanced on one CHILD_SA.
    """
    tunnel = MagicMock()
    tunnel.get_associations.return_value = [IDENTITY]
    return IPsecPolicyEnforcementEvidence(tunnel, [SPI], {}, {}, {}, {})


@pytest.mark.parametrize("flow,expected", [(FLOW, [IDENTITY]), (OTHER_FLOW, [])])
def test_control_flow_reports_covering_tunnels_and_counter_changes(monkeypatch, keyword, flow, expected):
    """Observations are returned for the caller to judge, whatever they show."""
    client, server = NonCallableMock(), NonCallableMock()
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", lambda connection: IPsecPolicySAOutput(SA))
    read_sequence(monkeypatch, keyword, {client: iter([xfrm(100, 1), xfrm(100, 1)]), server: iter([xfrm(50, 1), xfrm(60, 2)])})
    traffic = MagicMock()
    traffic.get_flow.return_value = flow
    evidence = keyword.observe_control_flow(scenario_with(traffic), selected_evidence(), client, server)
    assert evidence.get_matching_tunnels() == expected
    assert evidence.get_flow() is flow
    assert evidence.get_client_after() == evidence.get_client_before()
    assert evidence.get_server_after() != evidence.get_server_before()
    assert evidence.get_traffic() is traffic.send_traffic.return_value


@pytest.mark.parametrize("swanctl", ["", SA.replace("uniqueid=1", "uniqueid=2"), SA.replace("k8s-node-node-b", "system-nodes")])
def test_control_flow_requires_the_selected_tunnel_to_remain_installed(monkeypatch, keyword, swanctl):
    """An empty, stale or unrelated read cannot turn into "no tunnel covers the flow"."""
    client, server = NonCallableMock(), NonCallableMock()
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", lambda connection: IPsecPolicySAOutput(swanctl))
    read_sequence(monkeypatch, keyword, {client: iter([xfrm(100, 1)]), server: iter([xfrm(50, 1)])})
    traffic = MagicMock()
    traffic.get_flow.return_value = OTHER_FLOW
    with pytest.raises(KeywordException, match="are not installed"):
        keyword.observe_control_flow(scenario_with(traffic), selected_evidence(), client, server)


def test_control_flow_to_another_listener_of_the_backend_reports_a_wider_tunnel(monkeypatch, keyword):
    """A control flow to the selected backend on another port is sent there and caught by a port-less selector."""
    client, server = NonCallableMock(), NonCallableMock()
    wide = SA.replace("remote-ts=[10.2.0.3/32[tcp/18080]]", "remote-ts=[10.2.0.3/32[tcp]]")
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", lambda connection: IPsecPolicySAOutput(wide))
    read_sequence(monkeypatch, keyword, {client: iter([xfrm(100, 1), xfrm(100, 1)]), server: iter([xfrm(50, 1), xfrm(50, 1)])})
    traffic = MagicMock()
    traffic.get_flow.return_value = IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18081)
    evidence = keyword.observe_control_flow(scenario_with(traffic), selected_evidence(), client, server, "tcp", 18081)
    traffic.send_traffic.assert_called_once_with(protocol="tcp", port=18081)
    traffic.get_flow.assert_called_once_with(protocol="tcp", port=18081)
    assert evidence.get_matching_tunnels() == [IDENTITY]


@pytest.mark.parametrize(
    "remote,flow,covered",
    [
        ("10.2.0.3/32[tcp/18080]", FLOW, True),
        ("10.2.0.3/32[tcp/18080]", IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18081), False),
        ("10.2.0.3/32[tcp]", IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18081), True),
        ("10.2.0.3/32", IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 9), True),
        ("10.2.0.3/32[tcp]", IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "udp", 18080), False),
        ("10.2.0.0/24[tcp/18000-18100]", IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.9", "tcp", 18081), True),
        ("10.2.0.3/32[tcp]", OTHER_FLOW, False),
        ("10.2.0.3/32[tcp]", IPsecPolicyFlow("192.0.2.9", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18080), False),
    ],
)
def test_child_sa_covers_flows_that_wider_selectors_include(remote, flow, covered):
    """Selectors without a port or protocol, or with a range, cover more than the exact policy flow."""
    child = IPsecPolicySAOutput(SA.replace("remote-ts=[10.2.0.3/32[tcp/18080]]", f"remote-ts=[{remote}]")).get_installed_tunnels()[0]
    assert child.covers(flow) is covered


def test_child_sa_without_a_local_protocol_covers_every_protocol():
    """A local selector without a protocol lets a remote selector without one cover UDP as well."""
    child = IPsecPolicySAOutput(SA.replace("local-ts=[10.1.0.0/24[tcp]]", "local-ts=[10.1.0.0/24]").replace("remote-ts=[10.2.0.3/32[tcp/18080]]", "remote-ts=[10.2.0.3/32]")).get_installed_tunnels()[0]
    assert child.covers(IPsecPolicyFlow("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "udp", 18080)) is True


def test_child_sa_covers_any_source_port_of_a_local_port_range():
    """The client's source port is unknown, so a local port range is taken to include it."""
    child = IPsecPolicySAOutput(SA.replace("local-ts=[10.1.0.0/24[tcp]]", "local-ts=[10.1.0.0/24[tcp/30000-60000]]")).get_installed_tunnels()[0]
    assert child.covers(FLOW) is True


def test_child_sa_matches_a_flow_object_like_the_positional_form():
    """The flow object and the positional arguments select the same tunnels."""
    child = IPsecPolicySAOutput(SA).get_installed_tunnels()[0]
    for flow in (FLOW, OTHER_FLOW):
        positional = (flow.get_client_host(), flow.get_server_host(), flow.get_client_address(), flow.get_server_address(), flow.get_protocol(), flow.get_port())
        assert child.matches(flow) == child.matches_flow(*positional)
    assert child.matches(FLOW) is True
    assert child.matches(OTHER_FLOW) is False


def test_flow_object_describes_itself_for_logs():
    """The flow is readable in logs without unpacking it."""
    assert str(FLOW) == "tcp/18080 10.1.0.7 on 192.0.2.1 -> 10.2.0.3 on 192.0.2.2"


def test_pods_do_not_wait_out_the_default_termination_grace_period():
    """Test pods run Python as PID 1, which ignores SIGTERM; teardown must not wait for it."""
    manifest = IPsecPolicyTrafficKeywords._render_template("ipsec_policy_pod.yaml", metadata={"name": "pod"}, node="node-a", lifetime=3600, role="client", image="image", command=["true"], script_name="script")
    assert manifest["spec"]["terminationGracePeriodSeconds"] == 1


def test_create_scenario_registers_recovery_before_creating_resources(keyword):
    """A failure while creating resources still leaves cleanup registered."""
    manager = MagicMock()
    traffic_input = IPsecPolicyTrafficInput("image", "node-a", "node-b")
    with patch(f"{MODULE}.IPsecPolicyTrafficKeywords") as keywords_class:
        manager.attach_mock(keywords_class.return_value, "traffic")
        scenario = keyword.create_scenario(manager.addfinalizer, traffic_input, with_policy=True, exclusive=True)
    assert [item[0] for item in manager.mock_calls if "__" not in item[0]] == ["addfinalizer", "traffic.capture_state", "traffic.create_traffic_fixture", "traffic.create_service_policy"]
    assert scenario.get_traffic() is keywords_class.return_value
    assert manager.traffic.capture_state.call_args == call(scenario.get_pending_cleanup().append, exclusive=True)


@pytest.mark.parametrize("exclusive", [True, False])
def test_create_scenario_passes_the_callers_exclusive_assignment(keyword, exclusive):
    """The keyword does not claim the lab exclusively on the caller's behalf."""
    with patch(f"{MODULE}.IPsecPolicyTrafficKeywords") as keywords_class:
        scenario = keyword.create_scenario(MagicMock(), IPsecPolicyTrafficInput("image", "node-a", "node-b"), with_policy=False, exclusive=exclusive)
    assert keywords_class.return_value.capture_state.call_args == call(scenario.get_pending_cleanup().append, exclusive=exclusive)


def test_create_scenario_without_policy_does_not_select_the_service(keyword):
    """A control scenario never creates a policy."""
    with patch(f"{MODULE}.IPsecPolicyTrafficKeywords") as keywords_class:
        keyword.create_scenario(MagicMock(), IPsecPolicyTrafficInput("image", "node-a", "node-b"), with_policy=False, exclusive=True)
    keywords_class.return_value.create_service_policy.assert_not_called()


def test_restore_scenario_runs_in_reverse_and_retains_a_failed_step(keyword):
    """A failed cleanup step stays pending and is retried by the next call."""
    scenario = scenario_with(MagicMock())
    order = []
    attempts = {"failing": 0}

    def failing() -> None:
        """Fail once, then succeed."""
        attempts["failing"] += 1
        if attempts["failing"] == 1:
            raise RuntimeError("transient")
        order.append("failing")

    scenario.get_pending_cleanup().extend([lambda: order.append("first"), failing, lambda: order.append("last")])
    with pytest.raises(RuntimeError, match="transient"):
        keyword.restore_scenario(scenario)
    assert order == ["last"]
    assert len(scenario.get_pending_cleanup()) == 2
    keyword.restore_scenario(scenario)
    assert order == ["last", "failing", "first"]
    assert scenario.get_pending_cleanup() == []


def test_restore_scenario_is_silent_once_clean(keyword):
    """A finalizer after inline cleanup neither logs nor acts."""
    with patch(f"{MODULE}.get_logger") as logger:
        keyword.restore_scenario(scenario_with(MagicMock()))
    logger.assert_not_called()


def test_get_flow_resolves_hosts_pod_and_endpoint_addresses():
    """The flow used for tunnel matching is built from independent observations."""
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    connection.send.return_value = json.dumps({"spec": {"nodeName": "node-a"}, "status": {"podIPs": [{"ip": "10.1.0.7"}]}})
    addresses = NonCallableMock()
    addresses.get_address.side_effect = lambda node: {"node-a": "192.0.2.1", "node-b": "192.0.2.2"}[node]
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
        traffic = IPsecPolicyTrafficKeywords(connection, "/config")
        traffic.traffic_input = IPsecPolicyTrafficInput("image", "node-a", "node-b")
        traffic.cluster_addresses = addresses
        with patch.object(traffic, "wait_for_endpoint", return_value="10.2.0.3"):
            flow = traffic.get_flow()
    assert str(flow) == str(FLOW)
    assert (flow.get_client_host(), flow.get_server_host(), flow.get_client_address(), flow.get_server_address(), flow.get_protocol(), flow.get_port()) == ("192.0.2.1", "192.0.2.2", "10.1.0.7", "10.2.0.3", "tcp", 18080)


def test_scenario_describes_its_run_and_pending_cleanup():
    """Scenarios are readable in logs without unpacking them."""
    traffic = MagicMock()
    traffic.get_state_keywords.return_value.get_run_id.return_value = "run-1"
    scenario = scenario_with(traffic)
    scenario.get_pending_cleanup().append(lambda: None)
    assert str(scenario) == "scenario run-1 with 1 pending cleanup steps"


def nodes_json(addresses: dict) -> str:
    """Build kubectl get nodes JSON with InternalIPs in order.

    Args:
        addresses (dict): InternalIP lists by node name.

    Returns:
        str: Node list JSON.
    """
    items = [{"metadata": {"name": name}, "status": {"addresses": [{"type": "InternalIP", "address": address} for address in ips] + [{"type": "Hostname", "address": name}]}} for name, ips in addresses.items()]
    return json.dumps({"items": items})


def cluster_host_family(keyword: IPsecPolicyEnforcementKeywords, eligible: tuple, addresses: dict) -> int:
    """Read the cluster-host family with mocked DaemonSet and node reads.

    Args:
        keyword (IPsecPolicyEnforcementKeywords): Keywords under test.
        eligible (tuple): Node names the agent DaemonSet schedules on.
        addresses (dict): InternalIP lists by node name.

    Returns:
        int: The family the keyword returns.
    """
    with patch(f"{MODULE}.KubectlGetDaemonsetsKeywords") as daemonsets, patch("keywords.k8s.node.kubectl_nodes_keywords.KubectlNodesKeywords.get_nodes_allocatable_resources") as read:
        daemonsets.return_value.get_daemonset_workload.return_value.get_eligible_nodes.return_value = eligible
        read.return_value = KubectlNodesJSONOutput(nodes_json(addresses))
        return keyword.get_cluster_host_family()


@pytest.mark.parametrize(
    "addresses,expected",
    [
        ({"controller-0": ["192.168.206.2"], "controller-1": ["192.168.206.3"]}, 4),
        ({"controller-0": ["fd00:206::2"], "controller-1": ["fd00:206::3"]}, 6),
        ({"controller-0": ["fd00:206::2", "192.168.206.2"], "controller-1": ["fd00:206::3", "192.168.206.3"]}, 6),
        ({"controller-0": ["192.168.206.2", "fd00:206::2"], "controller-1": ["192.168.206.3", "fd00:206::3"]}, 4),
    ],
)
def test_cluster_host_family_is_the_primary_internal_ip_family(keyword, addresses, expected):
    """The first InternalIP decides, whatever the OAM family is."""
    assert cluster_host_family(keyword, ("controller-0", "controller-1"), addresses) == expected


def test_cluster_host_family_ignores_nodes_without_the_agent(keyword):
    """A node the agent does not run on cannot change the family."""
    addresses = {"controller-0": ["fd00:206::2"], "controller-1": ["fd00:206::3"], "storage-0": ["192.168.206.9"]}
    assert cluster_host_family(keyword, ("controller-0", "controller-1"), addresses) == 6


@pytest.mark.parametrize(
    "addresses,message",
    [
        ({"controller-0": ["fd00:206::2"], "controller-1": ["192.168.206.3"]}, "disagree"),
        ({"controller-0": ["fd00:206::2"]}, "Could not read every policy node"),
        ({}, "Could not read every policy node"),
        ({"controller-0": ["fd00:206::2"], "controller-1": []}, "has no InternalIP"),
    ],
)
def test_cluster_host_family_rejects_inconsistent_or_missing_nodes(keyword, addresses, message):
    """Mixed families, missing nodes or nodes without addresses fail instead of guessing."""
    with pytest.raises(KeywordException, match=message):
        cluster_host_family(keyword, ("controller-0", "controller-1"), addresses)
