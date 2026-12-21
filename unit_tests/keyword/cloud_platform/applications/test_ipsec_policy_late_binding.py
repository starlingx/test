"""Late Service binding keywords without controller operations."""

import json
from collections.abc import Callable
from unittest.mock import MagicMock, NonCallableMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_scenario import IPsecPolicyScenario
from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import IPsecPolicyTrafficKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_configuration_output import IPsecPolicyConfigurationOutput
from keywords.cloud_platform.applications.object.ipsec_policy_selector_output import IPsecPolicySelectorOutput
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput

ENFORCEMENT = "keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords"
TRAFFIC = "keywords.cloud_platform.applications.ipsec_policy_traffic_keywords"
SERVICE = "run1-service"
ENDPOINT_TEXT = f"tcp_{SERVICE}_egress remote 10.2.0.3/32[tcp/18080]\n"
INPUT = IPsecPolicyTrafficInput("image@sha256:" + "a" * 64, "node-a", "node-b")


def configmap(children: dict) -> IPsecPolicyConfigurationOutput:
    """Build the per-node ConfigMap the operator generates.

    Args:
        children (dict): Child name to its local and remote selectors, as (local, remote).

    Returns:
        IPsecPolicyConfigurationOutput: Parsed ConfigMap.
    """
    connections = [{"Name": "k8s-node-node-b", "Children": {name: {"Mode": "TUNNEL", "LocalTrafficSelectors": local, "RemoteTrafficSelectors": remote} for name, (local, remote) in children.items()}}] if children else None
    return IPsecPolicyConfigurationOutput(json.dumps({"data": {"connections": json.dumps(connections), "local_conn": "null"}}))


def reading(address: str | None, other: bool = False) -> IPsecPolicySelectorOutput:
    """Build one node's readings for the Service, optionally with an unrelated Service's child.

    Args:
        address (str | None): Endpoint IP the Service has, or None when it has no children.
        other (bool): Whether an unrelated Service's child is also published.

    Returns:
        IPsecPolicySelectorOutput: Readings from the three places.
    """
    children = {f"tcp_{SERVICE}_egress": (["10.1.0.0/24[tcp]"], [f"{address}[tcp/18080]"])} if address else {}
    if other:
        children["tcp_other-service_egress"] = (["10.1.0.0/24[tcp]"], ["10.9.9.9[tcp/18081]"])
    text = "".join(f"{name} local {local[0]} remote {remote[0].replace('[', '/32[', 1)}\n" for name, (local, remote) in children.items())
    return IPsecPolicySelectorOutput(SERVICE, configmap(children), text, text)


def test_null_connections_read_as_empty():
    """The operator marshals no connections as null, which must not be an invalid ConfigMap."""
    assert configmap({}).get_connections() == []


def test_null_is_the_only_accepted_non_list():
    """Other non-list values stay invalid."""
    content = json.dumps({"data": {"connections": json.dumps({}), "local_conn": "null"}})
    with pytest.raises(KeywordException, match="Invalid"):
        IPsecPolicyConfigurationOutput(content)


def test_selectors_keep_only_the_service_and_its_endpoint():
    """Pod subnet selectors and unrelated Services are not endpoint evidence."""
    output = reading("10.2.0.3", other=True)
    assert output.get_configmap_child_names() == [f"tcp_{SERVICE}_egress"]
    assert output.get_configmap_endpoints() == ["10.2.0.3[tcp/18080]"]
    assert output.has_endpoint_loaded("10.2.0.3[tcp/18080]") and output.has_endpoint_in_file("10.2.0.3[tcp/18080]")


def test_absent_service_has_no_selectors():
    """A Service without children reads as absent in every place, even with other Services published."""
    output = reading(None, other=True)
    assert (output.get_configmap_child_names(), output.get_configmap_endpoints(), output.has_child_in_file(), output.has_child_loaded()) == ([], [], False, False)


def test_endpoint_match_is_not_a_prefix_match():
    """An address that only starts like the expected one is another endpoint."""
    output = reading("10.2.0.34")
    assert not output.has_endpoint_loaded("10.2.0.3[tcp/18080]")
    assert not output.has_endpoint_loaded("0.2.0.34[tcp/18080]")
    assert not output.has_endpoint_loaded("10.2.0.34[tcp/18081]")


@pytest.fixture(autouse=True)
def quiet_logger():
    """Keep the keywords from needing a logger configuration."""
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch(f"{ENFORCEMENT}.get_logger"):
        yield


@pytest.fixture
def traffic(monkeypatch):
    """Provide fixture keywords and the list of their owned-resource operations, in order."""
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    keyword = IPsecPolicyTrafficKeywords(connection, "/config")
    addresses = NonCallableMock()
    addresses.get_node_names.return_value = ("node-a", "node-b")
    monkeypatch.setattr(keyword.policy_keywords, "get_eligible_nodes", lambda family: addresses)
    operations = []
    state = keyword.get_state_keywords()
    monkeypatch.setattr(state, "apply_owned_resource", lambda manifest: operations.append(("apply", manifest)))
    monkeypatch.setattr(state, "delete_owned_resource", lambda manifest: operations.append(("delete", manifest)))
    return keyword, operations


def test_begin_fixture_creates_nothing_and_allows_a_policy_first(traffic):
    """The policy can be created before any workload or Service."""
    keyword, operations = traffic
    keyword.begin_fixture(INPUT)
    assert operations == []
    keyword.create_service_policy()
    assert [(action, manifest["kind"]) for action, manifest in operations] == [("apply", "IPsecPolicy")]
    assert operations[0][1]["metadata"]["name"] == keyword.get_policy_name()


def test_service_is_deleted_as_it_was_created(traffic):
    """The deletion must name the registered Service."""
    keyword, operations = traffic
    keyword.begin_fixture(INPUT)
    with patch.object(keyword, "wait_for_endpoint", return_value="10.2.0.3"):
        keyword.create_service()
    keyword.delete_service()
    created, deleted = operations
    assert created[0] == "apply" and created[1]["kind"] == "Service" and created[1]["metadata"]["name"] == keyword.get_service_name()
    assert deleted == ("delete", created[1])


def test_server_is_deleted_then_created_again(traffic):
    """The server pod is replaced in this order, and readiness is awaited."""
    keyword, operations = traffic
    keyword.begin_fixture(INPUT)
    with patch(f"{TRAFFIC}.KubectlWaitPodKeywords") as wait:
        keyword.recreate_server()
    (first, deleted), (second, created) = operations
    assert (first, second) == ("delete", "apply")
    assert deleted["kind"] == "Pod" and deleted["metadata"]["name"].endswith("-server") and created == deleted
    wait.return_value.wait_for_pods_ready.assert_called_once()


def test_deferred_scenario_registers_recovery_and_creates_only_the_policy():
    """Recovery exists before the policy, and the policy is the only resource."""
    connection = NonCallableMock()
    keyword = IPsecPolicyEnforcementKeywords(connection, "/config")
    finalizers = []
    with patch(f"{ENFORCEMENT}.IPsecPolicyTrafficKeywords") as keywords:
        scenario = keyword.create_deferred_scenario(finalizers.append, INPUT, exclusive=False)
    assert len(finalizers) == 1
    traffic = keywords.return_value
    assert [item[0] for item in traffic.mock_calls] == ["capture_state", "begin_fixture", "create_service_policy"]
    assert traffic.capture_state.call_args.kwargs == {"exclusive": False}
    assert scenario.get_traffic() is traffic


def settled_keyword(monkeypatch: pytest.MonkeyPatch, readings: dict) -> tuple[IPsecPolicyEnforcementKeywords, IPsecPolicyScenario]:
    """Build keywords whose nodes publish the given readings and whose wait runs once.

    Args:
        monkeypatch (pytest.MonkeyPatch): Patch registry.
        readings (dict): Selector readings by node.

    Returns:
        tuple[IPsecPolicyEnforcementKeywords, IPsecPolicyScenario]: Keywords and a scenario for the Service.
    """
    keyword = IPsecPolicyEnforcementKeywords(NonCallableMock(), "/config")
    monkeypatch.setattr(keyword.policy_keywords, "read_policy_selectors", lambda node, connection, service: readings[node])
    traffic = MagicMock()
    traffic.get_service_name.return_value = SERVICE
    traffic.get_endpoint_selector.side_effect = lambda address: f"{address}[tcp/18080]"
    return keyword, IPsecPolicyScenario(traffic)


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


@pytest.mark.parametrize(
    "readings,present,absent,settles",
    [
        ({"a": reading("10.2.0.3"), "b": reading("10.2.0.3")}, ["10.2.0.3"], [], True),
        ({"a": reading("10.2.0.3"), "b": reading(None)}, ["10.2.0.3"], [], False),
        ({"a": reading("10.2.0.3"), "b": reading("10.2.0.3")}, ["10.2.0.4"], ["10.2.0.3"], False),
        ({"a": reading("10.2.0.4"), "b": reading("10.2.0.4")}, ["10.2.0.4"], ["10.2.0.3"], True),
        ({"a": reading(None, other=True), "b": reading(None)}, [], ["10.2.0.3"], True),
        ({"a": reading("10.2.0.3"), "b": reading(None)}, [], [], False),
    ],
)
def test_selectors_settle_only_when_every_node_agrees(monkeypatch, readings, present, absent, settles):
    """One lagging node, or an old endpoint that lingers, keeps the wait pending."""
    keyword, scenario = settled_keyword(monkeypatch, readings)
    connections = {"a": object(), "b": object()}
    with patch(f"{ENFORCEMENT}.validate_equals_with_retry", wait_once):
        if settles:
            assert keyword.wait_for_selectors(scenario, connections, present, absent) == readings
        else:
            with pytest.raises(KeywordException, match="not reached"):
                keyword.wait_for_selectors(scenario, connections, present, absent)


@pytest.mark.parametrize("in_file,in_loaded", [("", ENDPOINT_TEXT), (ENDPOINT_TEXT, ""), ("", "")])
def test_file_or_loaded_lag_keeps_the_wait_pending(monkeypatch, in_file, in_loaded):
    """The ConfigMap alone does not prove the agent wrote and loaded the endpoint."""
    lagging = IPsecPolicySelectorOutput(SERVICE, configmap({f"tcp_{SERVICE}_egress": (["10.1.0.0/24[tcp]"], ["10.2.0.3[tcp/18080]"])}), in_file, in_loaded)
    keyword, scenario = settled_keyword(monkeypatch, {"a": lagging})
    with patch(f"{ENFORCEMENT}.validate_equals_with_retry", wait_once), pytest.raises(KeywordException, match="not reached"):
        keyword.wait_for_selectors(scenario, {"a": object()}, ["10.2.0.3"], [])


@pytest.mark.parametrize("where", ["configmap", "file", "loaded"])
def test_old_endpoint_lingering_anywhere_keeps_the_wait_pending(monkeypatch, where):
    """The new endpoint is not enough while the old one is still published in any place."""
    new = "10.2.0.4[tcp/18080]"
    old = "10.2.0.3[tcp/18080]"
    children = {f"tcp_{SERVICE}_egress": (["10.1.0.0/24[tcp]"], [new, old] if where == "configmap" else [new])}
    text = f"tcp_{SERVICE}_egress remote 10.2.0.4/32[tcp/18080]\n"
    stale = text + "remote 10.2.0.3/32[tcp/18080]\n"
    output = IPsecPolicySelectorOutput(SERVICE, configmap(children), stale if where == "file" else text, stale if where == "loaded" else text)
    keyword, scenario = settled_keyword(monkeypatch, {"a": output})
    with patch(f"{ENFORCEMENT}.validate_equals_with_retry", wait_once), pytest.raises(KeywordException, match="not reached"):
        keyword.wait_for_selectors(scenario, {"a": object()}, ["10.2.0.4"], ["10.2.0.3"])
