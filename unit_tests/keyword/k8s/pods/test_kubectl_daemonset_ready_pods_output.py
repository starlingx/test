import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.k8s.pods.object.kubectl_daemonset_ready_pods_output import KubectlDaemonSetReadyPodsOutput
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject


def _pod(name: str, node: str) -> KubectlPodObject:
    """Build a pod object on a node.

    Args:
        name (str): Pod name.
        node (str): Node name.

    Returns:
        KubectlPodObject: The pod.
    """
    pod = KubectlPodObject(name)
    pod.set_node(node)
    return pod


def test_pods_and_node_names_are_sorted_by_node():
    """get_pods and get_node_names return the ready pods in node order."""
    output = KubectlDaemonSetReadyPodsOutput([_pod("agent-b", "worker-0"), _pod("agent-a", "controller-0")])
    assert [pod.get_name() for pod in output.get_pods()] == ["agent-a", "agent-b"]
    assert output.get_node_names() == ["controller-0", "worker-0"]


def test_pod_on_node_is_found_and_a_missing_node_raises():
    """get_pod_on_node returns the pod on that node, and a node with no ready pod raises a clear error."""
    output = KubectlDaemonSetReadyPodsOutput([_pod("agent-a", "controller-0")])
    assert output.get_pod_on_node("controller-0").get_name() == "agent-a"
    with pytest.raises(KeywordException, match="no ready DaemonSet pod on node worker-0"):
        output.get_pod_on_node("worker-0")
