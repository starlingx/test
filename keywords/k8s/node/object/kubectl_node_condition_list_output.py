"""Output object for the status.conditions of a Kubernetes Node."""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from keywords.k8s.node.object.kubectl_node_condition_object import KubectlNodeConditionObject


class KubectlNodeConditionListOutput:
    """Parses the status.conditions list from 'kubectl get node <name> -o json'."""

    def __init__(self, node_name: str, raw_conditions: List[Dict]) -> None:
        """Parse the raw condition dicts into KubectlNodeConditionObjects.

        Args:
            node_name (str): Name of the Node the conditions belong to.
            raw_conditions (List[Dict]): Entries of the Node's status.conditions.
        """
        self.node_name = node_name
        self.conditions: List[KubectlNodeConditionObject] = []
        for raw in raw_conditions:
            condition = KubectlNodeConditionObject()
            condition.set_type(raw.get("type", ""))
            condition.set_status(raw.get("status", ""))
            condition.set_reason(raw.get("reason"))
            condition.set_message(raw.get("message"))
            condition.set_last_heartbeat_time(self.parse_time(raw.get("lastHeartbeatTime")))
            condition.set_last_transition_time(self.parse_time(raw.get("lastTransitionTime")))
            self.conditions.append(condition)

    def parse_time(self, raw_time: Optional[str]) -> Optional[datetime]:
        """Parse a Kubernetes RFC 3339 timestamp.

        Args:
            raw_time (Optional[str]): Timestamp such as '2026-11-25T20:58:16Z'.

        Returns:
            Optional[datetime]: Timezone-aware UTC time, or None when not set.
        """
        if not raw_time:
            return None
        return datetime.strptime(raw_time, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

    def get_node_name(self) -> str:
        """Get the name of the Node.

        Returns:
            str: Node name.
        """
        return self.node_name

    def get_conditions(self) -> List[KubectlNodeConditionObject]:
        """Get all conditions of the Node.

        Returns:
            List[KubectlNodeConditionObject]: All conditions.
        """
        return self.conditions

    def get_condition_types(self) -> List[str]:
        """Get the types of all conditions of the Node.

        Returns:
            List[str]: Condition types.
        """
        return [condition.get_type() for condition in self.conditions]

    def is_condition_present(self, condition_type: str) -> bool:
        """Check whether the Node reports a condition of the given type.

        Args:
            condition_type (str): Condition type.

        Returns:
            bool: True if the condition is present.
        """
        return condition_type in self.get_condition_types()

    def get_condition(self, condition_type: str) -> KubectlNodeConditionObject:
        """Get the condition of the given type.

        Args:
            condition_type (str): Condition type.

        Returns:
            KubectlNodeConditionObject: Matching condition.

        Raises:
            ValueError: If the Node reports no condition of that type.
        """
        for condition in self.conditions:
            if condition.get_type() == condition_type:
                return condition
        raise ValueError(f"Node '{self.node_name}' has no condition '{condition_type}' (has {self.get_condition_types()})")

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"KubectlNodeConditionListOutput(node={self.node_name}, conditions={self.get_condition_types()})"
