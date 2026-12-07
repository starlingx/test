from framework.exceptions.keyword_exception import KeywordException
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject


class KubectlDaemonSetReadyPodsOutput:
    """The ready pods of a DaemonSet's current rollout, one per eligible node."""

    def __init__(self, pods: list[KubectlPodObject]):
        """Constructor.

        Args:
            pods (list[KubectlPodObject]): The ready pods, one per node.
        """
        self._pods = sorted(pods, key=lambda pod: pod.get_node())

    def get_pods(self) -> list[KubectlPodObject]:
        """Get the ready pods, sorted by node name.

        Returns:
            list[KubectlPodObject]: The ready pods.
        """
        return list(self._pods)

    def get_node_names(self) -> list[str]:
        """Get the names of the nodes that have a ready pod.

        Returns:
            list[str]: The node names, sorted.
        """
        return [pod.get_node() for pod in self.get_pods()]

    def get_pod_on_node(self, node_name: str) -> KubectlPodObject:
        """Get the ready pod on a node.

        Args:
            node_name (str): Node name.

        Returns:
            KubectlPodObject: The ready pod on that node.

        Raises:
            KeywordException: If there is no ready pod on that node.
        """
        for pod in self._pods:
            if pod.get_node() == node_name:
                return pod
        raise KeywordException(f"There is no ready DaemonSet pod on node {node_name}.")
