"""EndpointSlice reconciliation keywords without controller operations."""

import json
from collections.abc import Callable
from unittest.mock import MagicMock, NonCallableMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_scenario import IPsecPolicyScenario
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import OWNER_LABEL, IPsecPolicyStateKeywords
from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import IPsecPolicyTrafficKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_configuration_output import IPsecPolicyConfigurationOutput
from keywords.cloud_platform.applications.object.ipsec_policy_selector_output import IPsecPolicySelectorOutput
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.k8s.get_resource.object.endpoint_slice_list_output import EndpointSliceListOutput
from keywords.k8s.pods.object.pod_json_output import PodJsonOutput

ENFORCEMENT = "keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords"
TRAFFIC = "keywords.cloud_platform.applications.ipsec_policy_traffic_keywords"
IMAGE = "image@sha256:" + "a" * 64
SERVICE = "run1-service"


def deployment_input(replicas: int | None = 1) -> IPsecPolicyTrafficInput:
    """Build a scenario input whose server is a Deployment on node-b.

    Args:
        replicas (int | None): Initial server replicas, or None for a single server pod.

    Returns:
        IPsecPolicyTrafficInput: Scenario input.
    """
    return IPsecPolicyTrafficInput(IMAGE, "node-a", "node-b", server_replicas=replicas)


def pod(uid: str, address: str, node: str = "node-b", deleting: bool = False) -> dict:
    """Build a server pod record.

    Args:
        uid (str): Pod UID, also used in its name.
        address (str): Pod IP.
        node (str): Node the pod runs on.
        deleting (bool): Whether the pod is being deleted.

    Returns:
        dict: Pod record as kubectl returns it.
    """
    metadata = {"name": f"run1-server-{uid}", "uid": uid}
    if deleting:
        metadata["deletionTimestamp"] = "2026-01-01T00:00:00Z"
    return {"metadata": metadata, "spec": {"nodeName": node}, "status": {"podIPs": [{"ip": address}]}}


def endpoint(uid: str, address: str, node: str = "node-b", ready: bool = True, terminating: bool = False) -> dict:
    """Build an EndpointSlice endpoint.

    Args:
        uid (str): Target pod UID.
        address (str): Endpoint IP.
        node (str): Node the endpoint runs on.
        ready (bool): Ready condition.
        terminating (bool): Terminating condition.

    Returns:
        dict: Endpoint as the EndpointSlice publishes it.
    """
    return {"addresses": [address], "conditions": {"ready": ready, "terminating": terminating}, "nodeName": node, "targetRef": {"kind": "Pod", "uid": uid, "name": f"run1-server-{uid}"}}


def slices(endpoints: list[dict], service: str = SERVICE, address_type: str = "IPv4") -> str:
    """Build an EndpointSlice list holding one slice of a Service.

    Args:
        endpoints (list[dict]): Endpoints of the slice.
        service (str): Service the slice belongs to.
        address_type (str): Address type of the slice.

    Returns:
        str: EndpointSlice list JSON.
    """
    return json.dumps({"items": [{"metadata": {"labels": {"kubernetes.io/service-name": service}}, "addressType": address_type, "ports": [{"port": 18080, "protocol": "TCP"}], "endpoints": endpoints}]})


def wait_once(function: Callable, *args: object, **kwargs: object) -> object:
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


@pytest.fixture(autouse=True)
def quiet_logger():
    """Keep the keywords from needing a logger configuration."""
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch(f"{ENFORCEMENT}.get_logger"):
        yield


@pytest.fixture
def traffic(monkeypatch):
    """Provide fixture keywords for a Deployment scenario and the list of their owned-resource operations."""
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    keyword = IPsecPolicyTrafficKeywords(connection, "/config")
    addresses = NonCallableMock()
    addresses.get_node_names.return_value = ("node-a", "node-b")
    monkeypatch.setattr(keyword.policy_keywords, "get_eligible_nodes", lambda family: addresses)
    operations = []
    state = keyword.get_state_keywords()
    monkeypatch.setattr(state, "get_run_id", lambda: "run1")
    monkeypatch.setattr(state, "apply_owned_resource", lambda manifest: operations.append(("apply", manifest)))
    return keyword, operations


def observe(keyword: IPsecPolicyTrafficKeywords, pods: list[dict], content: str, replicas: int) -> list:
    """Run the server endpoint wait once against fixed pod and EndpointSlice readings.

    Args:
        keyword (IPsecPolicyTrafficKeywords): Fixture keywords with a begun Deployment scenario.
        pods (list[dict]): Server pod records.
        content (str): EndpointSlice list JSON.
        replicas (int): Expected replicas.

    Returns:
        list: Settled endpoints.
    """
    with patch(f"{TRAFFIC}.KubectlGetPodsKeywords") as get_pods, patch(f"{TRAFFIC}.KubectlGetResourceKeywords") as get_resource, patch(f"{TRAFFIC}.validate_equals_with_retry", side_effect=wait_once):
        get_pods.return_value.get_pods_json.return_value.get_pod_records.return_value = pods
        get_resource.return_value.get_resource_field.return_value = content
        endpoints = keyword.wait_for_server_endpoints(replicas)
    get_pods.return_value.get_pods_json.assert_called_with("run1", "app=run1-server")
    return endpoints


def test_endpoints_keep_every_address_and_condition():
    """All endpoints of the Service and family are returned with their conditions, sorted by address."""
    content = slices([endpoint("b", "10.2.0.9", terminating=True, ready=False), endpoint("a", "10.2.0.3"), {"addresses": ["10.2.0.5"], "conditions": {}}])
    output = EndpointSliceListOutput(content).get_endpoints(SERVICE, 4)
    assert [(item.get_address(), item.get_pod_uid(), item.get_pod_name(), item.get_node_name(), item.is_serving()) for item in output] == [
        ("10.2.0.3", "a", "run1-server-a", "node-b", True),
        ("10.2.0.5", None, None, None, False),
        ("10.2.0.9", "b", "run1-server-b", "node-b", False),
    ]


def test_endpoints_of_other_services_and_families_are_ignored():
    """Another Service's slice and another family's address are not the Service's endpoints."""
    other = json.loads(slices([endpoint("c", "10.2.0.4")], service="other"))["items"]
    mixed = json.loads(slices([endpoint("a", "10.2.0.3"), endpoint("d", "2001:db8::3")]))["items"]
    output = EndpointSliceListOutput(json.dumps({"items": other + mixed}))
    assert [item.get_address() for item in output.get_endpoints(SERVICE, 4)] == ["10.2.0.3"]
    assert [item.get_address() for item in output.get_endpoints(SERVICE, 6)] == ["2001:db8::3"]
    assert EndpointSliceListOutput(json.dumps({"items": [{"metadata": {"labels": {"kubernetes.io/service-name": SERVICE}}, "endpoints": None}]})).get_endpoints(SERVICE, 4) == []


def test_terminating_endpoint_is_not_ready():
    """A terminating endpoint that still reports ready does not serve."""
    output = EndpointSliceListOutput(slices([endpoint("a", "10.2.0.3", ready=True, terminating=True)])).get_endpoints(SERVICE, 4)
    assert not output[0].is_serving()


def test_pod_name_and_deletion():
    """The pod name and a deletion timestamp are read from the pod."""
    assert PodJsonOutput(pod("a", "10.2.0.3")).get_name() == "run1-server-a"
    assert not PodJsonOutput(pod("a", "10.2.0.3")).is_deleting()
    assert PodJsonOutput(pod("a", "10.2.0.3", deleting=True)).is_deleting()


def test_server_deployment_keeps_the_pod_placement_and_probe(traffic):
    """The Deployment pins its restartable pods to the server node and selects them by the Service label."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    manifest = keyword._build_server_manifest()
    single = keyword._build_pod_manifest("server")
    assert (manifest["apiVersion"], manifest["kind"], manifest["spec"]["replicas"]) == ("apps/v1", "Deployment", 2)
    assert manifest["metadata"] == single["metadata"] == {"name": "run1-server", "namespace": "run1", "labels": {OWNER_LABEL: "run1", "app": "run1-server"}}
    template = manifest["spec"]["template"]
    assert manifest["spec"]["selector"] == {"matchLabels": {"app": "run1-server"}}
    assert template["metadata"]["labels"] == {OWNER_LABEL: "run1", "app": "run1-server"}
    assert (template["spec"]["nodeName"], template["spec"]["restartPolicy"]) == ("node-b", "Always")
    assert "activeDeadlineSeconds" not in template["spec"]
    assert template["spec"]["containers"] == single["spec"]["containers"]
    assert "readinessProbe" in template["spec"]["containers"][0]


def test_single_server_stays_a_pod(traffic):
    """Without replicas the server is the same single pod as before."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(None))
    assert keyword._build_server_manifest() == keyword._build_pod_manifest("server")
    assert keyword._build_server_manifest()["spec"]["restartPolicy"] == "Never"


@pytest.mark.parametrize("replicas", [0, -1, 1.0, True])
def test_invalid_replicas_are_rejected(traffic, replicas):
    """Only a positive integer replica count is accepted."""
    keyword, _ = traffic
    with pytest.raises(KeywordException, match="positive integer"):
        keyword.begin_fixture(deployment_input(replicas))


def test_workloads_wait_for_the_rollout_before_the_pods(traffic):
    """The Deployment, then the client are created, and the rollout is awaited before pod readiness."""
    keyword, operations = traffic
    keyword.begin_fixture(deployment_input(1))
    calls = MagicMock()
    with patch(f"{TRAFFIC}.KubectlRolloutStatusKeywords", calls.rollout), patch(f"{TRAFFIC}.KubectlWaitPodKeywords", calls.wait):
        keyword.create_workloads()
    assert [manifest["kind"] for _, manifest in operations] == ["Namespace", "ConfigMap", "Deployment", "Pod"]
    assert [name for name, _, _ in calls.mock_calls if not name.endswith(")")] == ["rollout", "rollout().wait_for_deployment_rollout", "wait", "wait().wait_for_pods_ready"]
    calls.rollout.return_value.wait_for_deployment_rollout.assert_called_once_with("run1", "run1-server", timeout=120)


def test_single_server_workloads_skip_the_rollout(traffic):
    """A single server pod has no rollout to wait for."""
    keyword, operations = traffic
    keyword.begin_fixture(deployment_input(None))
    with patch(f"{TRAFFIC}.KubectlRolloutStatusKeywords") as rollout, patch(f"{TRAFFIC}.KubectlWaitPodKeywords"):
        keyword.create_workloads()
    assert [manifest["kind"] for _, manifest in operations] == ["Namespace", "ConfigMap", "Pod", "Pod"]
    rollout.assert_not_called()


def test_endpoints_settle_when_every_pod_has_one_ready_endpoint(traffic):
    """Each current pod published exactly once on its node and address settles the wait."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    endpoints = observe(keyword, [pod("a", "10.2.0.3"), pod("b", "10.2.0.4")], slices([endpoint("b", "10.2.0.4"), endpoint("a", "10.2.0.3")]), 2)
    assert [(item.get_address(), item.get_pod_uid()) for item in endpoints] == [("10.2.0.3", "a"), ("10.2.0.4", "b")]


@pytest.mark.parametrize(
    "pods,endpoints",
    [
        ([pod("b", "10.2.0.4")], [endpoint("a", "10.2.0.3"), endpoint("b", "10.2.0.4")]),
        ([pod("a", "10.2.0.3", deleting=True), pod("b", "10.2.0.4")], [endpoint("a", "10.2.0.3", ready=False, terminating=True), endpoint("b", "10.2.0.4")]),
        ([pod("b", "10.2.0.4")], [endpoint("b", "10.2.0.4", ready=False)]),
        ([pod("b", "10.2.0.4")], [endpoint("b", "10.2.0.5")]),
        ([pod("b", "10.2.0.4"), pod("c", "10.2.0.6")], [endpoint("b", "10.2.0.4")]),
        ([pod("b", "10.2.0.4")], [endpoint("b", "10.2.0.4"), endpoint("b", "10.2.0.4")]),
        ([pod("b", "10.2.0.4")], []),
        ([pod("b", "10.2.0.4")], [endpoint("b", "10.2.0.4", node="node-a")]),
    ],
    ids=["stale-endpoint", "terminating-endpoint", "not-ready", "wrong-address", "extra-pod", "duplicate", "unpublished", "wrong-node"],
)
def test_endpoints_stay_pending_until_only_current_pods_are_published(traffic, pods, endpoints):
    """Stale, terminating, not ready, mismatched, duplicate or missing endpoints keep the wait pending."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    with pytest.raises(KeywordException, match="not reached"):
        observe(keyword, pods, slices(endpoints), 1)


def test_deleting_pod_without_an_endpoint_does_not_block(traffic):
    """A pod still being deleted after its endpoint is gone is not a current pod."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    endpoints = observe(keyword, [pod("a", "10.2.0.3", deleting=True), pod("b", "10.2.0.4")], slices([endpoint("b", "10.2.0.4")]), 1)
    assert [item.get_pod_uid() for item in endpoints] == ["b"]


def test_two_endpoints_of_one_pod_are_not_two_replicas(traffic):
    """Each replica needs its own endpoint, so one pod published twice keeps the wait pending."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    with pytest.raises(KeywordException, match="not reached"):
        observe(keyword, [pod("a", "10.2.0.3"), pod("b", "10.2.0.4")], slices([endpoint("a", "10.2.0.3"), endpoint("a", "10.2.0.3")]), 2)


def test_server_pod_off_the_server_node_fails(traffic):
    """A replica on another node breaks the declared placement."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    with pytest.raises(KeywordException, match="outside node-b"):
        observe(keyword, [pod("a", "10.2.0.3", node="node-a")], slices([endpoint("a", "10.2.0.3", node="node-a")]), 1)


def test_pending_unscheduled_pod_is_not_misplaced(traffic):
    """A pod not yet bound to a node keeps the wait pending instead of failing."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    unscheduled = pod("a", "10.2.0.3")
    del unscheduled["spec"]["nodeName"]
    with pytest.raises(KeywordException, match="not reached"):
        observe(keyword, [unscheduled], slices([]), 1)


def test_replace_deletes_only_a_current_server_pod(traffic, monkeypatch):
    """The named pod must be a current server pod, and it is deleted in the owned namespace."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    monkeypatch.setattr(keyword, "_get_server_pods", lambda: {"a": PodJsonOutput(pod("a", "10.2.0.3"))})
    with patch(f"{TRAFFIC}.KubectlDeletePodsKeywords") as delete:
        with pytest.raises(KeywordException, match="not a current server pod"):
            keyword.replace_server_pod("run1-client")
        delete.assert_not_called()
        keyword.replace_server_pod("run1-server-a")
    delete.return_value.delete_pod.assert_called_once_with("run1-server-a", "run1")


def test_scale_runs_on_the_owned_deployment(traffic):
    """Scaling targets the scenario's Deployment in its namespace."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(1))
    with patch(f"{TRAFFIC}.KubectlScaleDeploymentsKeywords") as scale:
        with pytest.raises(KeywordException, match="positive integer"):
            keyword.scale_server(0)
        keyword.scale_server(2)
    scale.return_value.scale_deployment.assert_called_once_with("run1-server", 2, "run1")


def test_single_server_pod_cannot_be_scaled_or_replaced(traffic):
    """Only a Deployment has a ReplicaSet to scale or to replace its pods."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(None))
    with patch(f"{TRAFFIC}.KubectlScaleDeploymentsKeywords") as scale, patch(f"{TRAFFIC}.KubectlDeletePodsKeywords") as delete:
        with pytest.raises(KeywordException, match="cannot be scaled"):
            keyword.scale_server(2)
        with pytest.raises(KeywordException, match="replaced by its ReplicaSet"):
            keyword.replace_server_pod("run1-server")
    scale.assert_not_called()
    delete.assert_not_called()


def test_deployment_traffic_needs_an_explicit_endpoint(traffic):
    """With several endpoints, the single-pod endpoint reader refuses to guess."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    with pytest.raises(KeywordException, match="pass the endpoint address"):
        keyword.wait_for_endpoint()


def test_traffic_goes_to_a_current_ready_endpoint_only(traffic, monkeypatch):
    """A requested address must be a ready endpoint of a current pod, and the client sends to it."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    monkeypatch.setattr(keyword, "_get_server_pods", lambda: {"a": PodJsonOutput(pod("a", "10.2.0.3")), "b": PodJsonOutput(pod("b", "10.2.0.4"))})
    monkeypatch.setattr(keyword, "_read_endpoints", lambda: EndpointSliceListOutput(slices([endpoint("a", "10.2.0.3"), endpoint("b", "10.2.0.4", ready=False), endpoint("old", "10.2.0.2")])).get_endpoints(SERVICE, 4))
    with patch(f"{TRAFFIC}.KubectlExecInPodsKeywords") as execute, patch(f"{TRAFFIC}.uuid4") as nonce:
        nonce.return_value.hex = "fresh"
        execute.return_value.run_pod_exec_cmd.return_value = [json.dumps({"nonce": "fresh", "server": "run1", "protocol": "tcp", "port": 18080, "count": 3, "address": "10.2.0.3"})]
        for address in ("10.2.0.4", "10.2.0.2", "10.2.0.9"):
            with pytest.raises(KeywordException, match="not a ready endpoint"):
                keyword.send_traffic(address=address)
        execute.assert_not_called()
        assert keyword.send_traffic(address="10.2.0.3").get_address() == "10.2.0.3"
    assert "--address 10.2.0.3 " in execute.return_value.run_pod_exec_cmd.call_args.args[1]


def test_policy_traffic_resolves_and_sends_to_the_requested_endpoint(traffic, monkeypatch):
    """The flow to match and the triggering traffic both use the requested endpoint."""
    keyword, _ = traffic
    keyword.begin_fixture(deployment_input(2))
    get_flow, send_traffic = MagicMock(), MagicMock()
    monkeypatch.setattr(keyword, "get_flow", get_flow)
    monkeypatch.setattr(keyword, "send_traffic", send_traffic)
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_security_associations", MagicMock(side_effect=RuntimeError("stop")))
    with patch(f"{TRAFFIC}.HostnameKeywords") as hostname, patch(f"{TRAFFIC}.validate_equals_with_retry", side_effect=wait_once):
        hostname.return_value.get_hostname.return_value = "node-a"
        with pytest.raises(RuntimeError, match="stop"):
            keyword.verify_policy_traffic("client", address="10.2.0.4")
    get_flow.assert_called_once_with(address="10.2.0.4")
    send_traffic.assert_called_once_with(address="10.2.0.4")


def reading(addresses: list[str]) -> IPsecPolicySelectorOutput:
    """Build one node's readings with egress selectors for the given endpoints.

    Args:
        addresses (list[str]): Endpoint IPs selected by the Service's child.

    Returns:
        IPsecPolicySelectorOutput: Readings from the three places.
    """
    remote = [f"{address}[tcp/18080]" for address in addresses]
    connections = [{"Name": "k8s-node-node-b", "Children": {f"tcp_{SERVICE}_egress": {"Mode": "TUNNEL", "LocalTrafficSelectors": ["10.1.0.0/24[tcp]"], "RemoteTrafficSelectors": remote}}}] if addresses else None
    configuration = IPsecPolicyConfigurationOutput(json.dumps({"data": {"connections": json.dumps(connections), "local_conn": "null"}}))
    text = "".join(f"tcp_{SERVICE}_egress remote {address}/32[tcp/18080]\n" for address in addresses)
    return IPsecPolicySelectorOutput(SERVICE, configuration, text, text)


@pytest.mark.parametrize(
    "readings,present,absent,settles",
    [
        ({"a": reading(["10.2.0.3", "10.2.0.4"]), "b": reading(["10.2.0.3", "10.2.0.4"])}, ["10.2.0.3", "10.2.0.4"], ["10.2.0.2"], True),
        ({"a": reading(["10.2.0.3", "10.2.0.4"]), "b": reading(["10.2.0.3"])}, ["10.2.0.3", "10.2.0.4"], [], False),
        ({"a": reading(["10.2.0.3"]), "b": reading(["10.2.0.3", "10.2.0.4"])}, ["10.2.0.3"], ["10.2.0.4"], False),
        ({"a": reading([]), "b": reading([])}, [], ["10.2.0.3"], True),
        ({"a": reading([]), "b": reading(["10.2.0.4"])}, [], [], False),
    ],
    ids=["all-present", "one-node-missing-one", "stale-on-one-node", "none", "child-left"],
)
def test_endpoint_selectors_settle_on_every_node(monkeypatch, readings, present, absent, settles):
    """Every expected endpoint must be on every node and no stale endpoint on any."""
    keyword = IPsecPolicyEnforcementKeywords(NonCallableMock(), "/config")
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_selectors", lambda node, connection, service: readings[node])
    scenario_traffic = MagicMock()
    scenario_traffic.get_service_name.return_value = SERVICE
    scenario_traffic.get_endpoint_selector.side_effect = lambda address: f"{address}[tcp/18080]"
    scenario = IPsecPolicyScenario(scenario_traffic)
    with patch(f"{ENFORCEMENT}.validate_equals_with_retry", side_effect=wait_once):
        if settles:
            assert keyword.wait_for_selectors(scenario, {"a": None, "b": None}, present, absent) == readings
        else:
            with pytest.raises(KeywordException, match="not reached"):
                keyword.wait_for_selectors(scenario, {"a": None, "b": None}, present, absent)


def test_selected_flow_sends_to_the_requested_endpoint():
    """The requested endpoint reaches both the tunnel verification and the counter traffic."""
    keyword = IPsecPolicyEnforcementKeywords(NonCallableMock(), "/config")
    scenario_traffic = MagicMock()
    with patch.object(keyword, "_get_outbound_spis", return_value=[1]), patch.object(keyword, "read_selected_states", side_effect=RuntimeError("stop")):
        with pytest.raises(RuntimeError, match="stop"):
            keyword.verify_selected_flow(IPsecPolicyScenario(scenario_traffic), "client", "server", "10.2.0.4")
    scenario_traffic.verify_policy_traffic.assert_called_once_with("client", address="10.2.0.4")


@pytest.mark.parametrize("kind,allowed", [("Deployment", True), ("StatefulSet", False)])
def test_owned_deployment_is_an_allowed_kind(kind, allowed):
    """The fixture state stages a Deployment in the owned namespace and still refuses other workload kinds."""
    state = IPsecPolicyStateKeywords(NonCallableMock(), "/config")
    state.captured = True
    run_id = state.get_run_id()
    manifest = {"apiVersion": "apps/v1", "kind": kind, "metadata": {"name": f"{run_id}-server", "namespace": run_id, "labels": {OWNER_LABEL: run_id}}}
    with patch.object(state, "_find_owned_resource", return_value=None), patch.object(state, "_write_owned_file") as write:
        if allowed:
            staged, path = state._stage_owned_resource(manifest)
            assert staged == manifest and state.get_run_id() in path
            write.assert_called_once()
        else:
            with pytest.raises(KeywordException, match="Unsupported"):
                state._stage_owned_resource(manifest)
            write.assert_not_called()
