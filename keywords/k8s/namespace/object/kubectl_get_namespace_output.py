"""Output of 'kubectl get namespace <name> -o json'."""

import json
from typing import List, Union

from keywords.k8s.namespace.object.kubectl_namespace_label_object import KubectlNamespaceLabelObject
from keywords.k8s.namespace.object.kubectl_namespace_object import KubectlNamespaceObject


class KubectlGetNamespaceOutput:
    """Parses the JSON of one namespace into a KubectlNamespaceObject with a list of label objects."""

    def __init__(self, raw_output: Union[List[str], str]):
        """
        Initialize and parse the raw kubectl output.

        Args:
            raw_output (Union[List[str], str]): raw JSON output of 'kubectl get namespace <name> -o json'.
        """
        if isinstance(raw_output, list):
            raw_output = "\n".join(raw_output)
        parsed = json.loads(raw_output)
        metadata = parsed.get("metadata", {})
        self.namespace = KubectlNamespaceObject(metadata.get("name", ""))
        self.namespace.set_status(parsed.get("status", {}).get("phase"))
        self.namespace.set_labels([KubectlNamespaceLabelObject(key, value) for key, value in (metadata.get("labels") or {}).items()])

    def get_namespace(self) -> KubectlNamespaceObject:
        """
        Get the parsed namespace.

        Returns:
            KubectlNamespaceObject: the namespace, with its status and labels.
        """
        return self.namespace
