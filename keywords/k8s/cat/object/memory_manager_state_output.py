"""
Parser for Kubernetes kubelet memory manager state file.

This module handles parsing of /var/lib/kubelet/memory_manager_state JSON content
into structured MemoryManagerStateObject instances.
"""

import json5

from keywords.k8s.cat.object.memory_manager_state_object import MemoryManagerStateObject


class MemoryManagerStateOutput:
    """Parses the raw content of the kubelet memory_manager_state file."""

    def __init__(self, memory_manager_state_output: str):
        """
        Parse memory manager state from JSON string.

        Args:
            memory_manager_state_output (str): Raw string output from running
                a "cat /var/lib/kubelet/memory_manager_state" command.

        Raises:
            ValueError: If the JSON content cannot be parsed.
        """
        try:
            dictionary_output = json5.loads(memory_manager_state_output)
        except Exception as e:
            raise ValueError(f"Failed to parse memory manager state as JSON: {e}\n" f"Content: {memory_manager_state_output[:500]}") from e

        self.memory_manager_state_object: MemoryManagerStateObject = MemoryManagerStateObject()

        if "policyName" in dictionary_output:
            self.memory_manager_state_object.set_policy_name(dictionary_output["policyName"])
        if "machineState" in dictionary_output:
            self.memory_manager_state_object.set_machine_state(dictionary_output["machineState"])
        if "entries" in dictionary_output:
            self.memory_manager_state_object.set_entries(dictionary_output["entries"])
        if "checksum" in dictionary_output:
            self.memory_manager_state_object.set_checksum(dictionary_output["checksum"])

    def get_memory_manager_state_object(self) -> MemoryManagerStateObject:
        """
        Get the parsed memory manager state object.

        Returns:
            MemoryManagerStateObject: The parsed memory manager state object.
        """
        return self.memory_manager_state_object

    def __repr__(self) -> str:
        """String representation for debugging."""
        obj = self.memory_manager_state_object
        return f"MemoryManagerStateOutput(" f"policy={obj.get_policy_name()}, " f"numa_nodes={obj.get_numa_node_count()})"
