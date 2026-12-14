"""Unit tests for KubectlNodesKeywords.validate_nodes_ready."""

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import NonCallableMagicMock, patch

import pytest

from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords


@pytest.fixture(autouse=True)
def _silence_loggers() -> Iterator[None]:
    """Silence the loggers the keyword base class and the validation library write to, which need configuration to exist.

    Yields:
        None: for the duration of each test.
    """
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
        yield


def _node(name: str, status: str) -> SimpleNamespace:
    """Build a stand-in node object.

    Args:
        name (str): The node name.
        status (str): The node status.

    Returns:
        SimpleNamespace: An object with get_name and get_status.
    """
    return SimpleNamespace(get_name=lambda: name, get_status=lambda: status)


def _validate_with_nodes(nodes: list[SimpleNamespace]) -> None:
    """Run validate_nodes_ready with 'kubectl get nodes' reporting the given nodes.

    BaseKeyword wraps callable attributes, so a NonCallableMagicMock is used for the connection.

    Args:
        nodes (list[SimpleNamespace]): The nodes the parsed output reports.
    """
    # An explicit kubeconfig path keeps the keyword from reading the lab configuration.
    keywords = KubectlNodesKeywords(NonCallableMagicMock(), kubeconfig_path="/tmp/fake-kubeconfig")
    parsed_output = SimpleNamespace(get_nodes=lambda: nodes)
    with patch.object(KubectlNodesKeywords, "get_kubectl_nodes", return_value=parsed_output):
        keywords.validate_nodes_ready()


def test_validate_nodes_ready_passes_when_every_node_is_ready() -> None:
    """Every node being Ready passes the validation."""
    _validate_with_nodes([_node("controller-0", "Ready"), _node("worker-0", "Ready")])


def test_validate_nodes_ready_fails_when_a_node_is_not_ready() -> None:
    """A node that is not Ready fails the validation."""
    with pytest.raises(Exception, match="Validation Failed"):
        _validate_with_nodes([_node("controller-0", "Ready"), _node("worker-0", "NotReady")])


def test_validate_nodes_ready_fails_when_a_node_is_ready_but_unschedulable() -> None:
    """A node reported as Ready,SchedulingDisabled is not counted as Ready."""
    with pytest.raises(Exception, match="Validation Failed"):
        _validate_with_nodes([_node("controller-0", "Ready,SchedulingDisabled")])


def test_validate_nodes_ready_fails_when_no_node_is_listed() -> None:
    """An empty node list is not treated as healthy."""
    with pytest.raises(Exception, match="Validation Failed"):
        _validate_with_nodes([])
