import json
from typing import Optional

from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.node.object.kubectl_node_condition_list_output import KubectlNodeConditionListOutput
from keywords.k8s.node.object.kubectl_node_labels_output import KubectlNodeLabelsOutput
from keywords.k8s.node.object.kubectl_nodes_json_output import KubectlNodesJSONOutput
from keywords.k8s.node.object.kubectl_nodes_output import KubectlNodesOutput


class KubectlNodesKeywords(K8sBaseKeyword):
    """
    Class for Kubectl "kubectl get nodes"  keywords
    """

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: Optional[str] = None, use_openrc: bool = True):
        """
        Constructor

        Args:
            ssh_connection(SSHConnection): SSH Connection object
            kubeconfig_path (Optional[str]): Custom KUBECONFIG path. If None, uses default from config.
            use_openrc (bool): Source platform openrc before kubectl commands. Defaults to True.
                Set to False for clusters (e.g. MicroK8s) where /etc/platform/openrc does not
                exist and KUBECONFIG alone is sufficient.
        """
        super().__init__(ssh_connection, kubeconfig_path, use_openrc)

    def get_kubectl_nodes(self) -> KubectlNodesOutput:
        """
        Gets the kubectl get nodes

        Returns:
            KubectlNodesOutput:  KubectlNodesOutput object

        """
        output = self.ssh_connection.send(self.source_and_export("kubectl get nodes"))
        self.validate_success_return_code(self.ssh_connection)
        kubectl_nodes_output = KubectlNodesOutput(output)

        return kubectl_nodes_output

    def get_nodes_allocatable_resources(self) -> KubectlNodesJSONOutput:
        """
        Gets allocatable resources for all nodes using JSON output.

        Returns:
            KubectlNodesJSONOutput: Object that parses and provides structured access to allocatable resources.
        """
        raw_out = self.ssh_connection.send(self.source_and_export("kubectl get nodes -o json"))
        self.validate_success_return_code(self.ssh_connection)

        text = "\n".join(raw_out) if isinstance(raw_out, list) else str(raw_out)
        return KubectlNodesJSONOutput(text)

    def get_node_labels(self, node_name: str) -> KubectlNodeLabelsOutput:
        """Gets all labels for a specific node.

        Args:
            node_name (str): Name of the node.

        Returns:
            KubectlNodeLabelsOutput: Output object with label data and helper methods.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get node {node_name} -o json"))
        self.validate_success_return_code(self.ssh_connection)
        raw_json = "\n".join(output) if isinstance(output, list) else str(output)
        node_data = json.loads(raw_json)
        labels = node_data.get("metadata", {}).get("labels", {})
        return KubectlNodeLabelsOutput(labels)

    def validate_nodes_ready(self) -> None:
        """Validate that every Kubernetes node is Ready.

        Runs: kubectl get nodes
        """
        nodes = self.get_kubectl_nodes().get_nodes()
        validate_greater_than(len(nodes), 0, "at least one node is listed")
        for node in nodes:
            validate_equals(node.get_status(), "Ready", f"node {node.get_name()} is Ready")

    def cordon_node(self, node_name: str) -> None:
        """Mark a node unschedulable. Running pods stay where they are.

        Args:
            node_name (str): Name of the node.
        """
        self.ssh_connection.send(self.k8s_config.export(f"kubectl cordon {node_name}"))
        self.validate_success_return_code(self.ssh_connection)

    def uncordon_node(self, node_name: str) -> None:
        """Mark a node schedulable again. Does nothing if it is not cordoned.

        Args:
            node_name (str): Name of the node.
        """
        self.ssh_connection.send(self.k8s_config.export(f"kubectl uncordon {node_name}"))
        self.validate_success_return_code(self.ssh_connection)

    def get_node_conditions(self, node_name: str) -> KubectlNodeConditionListOutput:
        """Gets the status conditions of a specific node.

        Args:
            node_name (str): Name of the node.

        Returns:
            KubectlNodeConditionListOutput: Output object with the node's conditions.
        """
        output = self.ssh_connection.send(self.k8s_config.export(f"kubectl get node {node_name} -o json"))
        self.validate_success_return_code(self.ssh_connection)
        raw_json = "\n".join(output) if isinstance(output, list) else str(output)
        node_data = json.loads(raw_json)
        conditions = node_data.get("status", {}).get("conditions", [])
        return KubectlNodeConditionListOutput(node_name, conditions)
