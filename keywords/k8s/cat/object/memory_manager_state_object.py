"""
Data model for Kubernetes kubelet memory manager state.

This module provides object representation and accessor methods for the contents
of /var/lib/kubelet/memory_manager_state, which tracks NUMA node memory allocations
for pods when using the Static memory manager policy.

Example JSON structure:
{
    "policyName": "Static",
    "machineState": {
        "0": {
            "numberOfAssignments": 1,
            "memoryMap": {
                "hugepages-1Gi": {
                    "total": 10737418240,
                    "systemReserved": 0,
                    "allocatable": 10737418240,
                    "reserved": 0,
                    "free": 10737418240
                },
                "memory": {
                    "total": 134391058432,
                    "systemReserved": 7392460800,
                    "allocatable": 116261179392,
                    "reserved": 838860800,
                    "free": 115422318592
                }
            },
            "cells": [0]
        },
        "1": {
            "numberOfAssignments": 0,
            "memoryMap": {
                "memory": {
                    "total": 133120458752,
                    "systemReserved": 1101004800,
                    "allocatable": 132019453952,
                    "reserved": 0,
                    "free": 132019453952
                }
            },
            "cells": [1]
        }
    },
    "entries": {
        "8242ec37-9df3-44fc-b603-59525aab46a8": {
            "guaranteed1": [
                {"numaAffinity": [0], "type": "memory", "size": 838860800}
            ]
        }
    },
    "checksum": 2462512081
}
"""


class MemoryInfoObject:
    """
    Object representation of memory information for a specific memory type on a NUMA node.

    Provides typed accessors for memory statistics instead of returning raw dictionaries.
    """

    def __init__(self):
        """Initialize an empty MemoryInfoObject."""
        self.total = 0
        self.system_reserved = 0
        self.allocatable = 0
        self.reserved = 0
        self.free = 0

    def set_total(self, total: int) -> None:
        """
        Set the total memory.

        Args:
            total (int): Total memory in bytes
        """
        self.total = total

    def get_total(self) -> int:
        """
        Get the total memory.

        Returns:
            int: Total memory in bytes
        """
        return self.total

    def set_system_reserved(self, system_reserved: int) -> None:
        """
        Set the system reserved memory.

        Args:
            system_reserved (int): System reserved memory in bytes
        """
        self.system_reserved = system_reserved

    def get_system_reserved(self) -> int:
        """
        Get the system reserved memory.

        Returns:
            int: System reserved memory in bytes
        """
        return self.system_reserved

    def set_allocatable(self, allocatable: int) -> None:
        """
        Set the allocatable memory.

        Args:
            allocatable (int): Allocatable memory in bytes
        """
        self.allocatable = allocatable

    def get_allocatable(self) -> int:
        """
        Get the allocatable memory.

        Returns:
            int: Allocatable memory in bytes
        """
        return self.allocatable

    def set_reserved(self, reserved: int) -> None:
        """
        Set the reserved memory.

        Args:
            reserved (int): Reserved memory in bytes
        """
        self.reserved = reserved

    def get_reserved(self) -> int:
        """
        Get the reserved memory.

        Returns:
            int: Reserved memory in bytes
        """
        return self.reserved

    def set_free(self, free: int) -> None:
        """
        Set the free memory.

        Args:
            free (int): Free memory in bytes
        """
        self.free = free

    def get_free(self) -> int:
        """
        Get the free memory.

        Returns:
            int: Free memory in bytes
        """
        return self.free

    def __repr__(self) -> str:
        """String representation for debugging."""
        return f"MemoryInfoObject(total={self.total}, system_reserved={self.system_reserved}, " f"allocatable={self.allocatable}, reserved={self.reserved}, free={self.free})"


class MemoryManagerStateObject:
    """
    Object representation of the contents of the "/var/lib/kubelet/memory_manager_state" file.

    Provides accessor methods for NUMA node memory information, pod memory assignments,
    and memory manager policy details.
    """

    # Valid memory types that can be tracked by the memory manager
    VALID_MEMORY_TYPES = {"memory", "hugepages-1Gi", "hugepages-2Mi"}

    def __init__(self):
        """Initialize an empty MemoryManagerStateObject."""
        self.policy_name = None
        self.machine_state = None
        self.entries = None
        self.checksum = None

    def set_policy_name(self, policy_name: str) -> None:
        """
        Set the memory manager policy name.

        Args:
            policy_name (str): The memory manager policy name (e.g., "Static", "None")
        """
        self.policy_name = policy_name

    def get_policy_name(self) -> str:
        """
        Get the memory manager policy name.

        Returns:
            str: The memory manager policy name
        """
        return self.policy_name

    def set_machine_state(self, machine_state: dict) -> None:
        """
        Set the machine state.

        Args:
            machine_state (dict): A dictionary containing NUMA node information indexed by node ID.
                Each node has numberOfAssignments, memoryMap, and cells.
        """
        self.machine_state = machine_state

    def get_machine_state(self) -> dict:
        """
        Get the machine state.

        Returns:
            dict: A dictionary containing NUMA node information indexed by node ID.
        """
        return self.machine_state

    def set_entries(self, entries: dict) -> None:
        """
        Set the pod memory assignment entries.

        Args:
            entries (dict): A dictionary of pod memory assignments. e.g.
                {
                    "pod-uuid": {
                        "container-name": [
                            {"numaAffinity": [0], "type": "memory", "size": 838860800}
                        ]
                    }
                }
        """
        self.entries = entries

    def get_entries(self) -> dict:
        """
        Get the pod memory assignment entries.

        Returns:
            dict: Dictionary of pod memory assignments.
        """
        return self.entries

    def set_checksum(self, checksum: int) -> None:
        """
        Set the state file checksum.

        Args:
            checksum (int): The checksum value from the memory manager state
        """
        self.checksum = checksum

    def get_checksum(self) -> int:
        """
        Get the state file checksum.

        Returns:
            int: The checksum value
        """
        return self.checksum

    def get_numa_node_assignments(self, numa_node_id: str) -> int:
        """
        Get the number of memory assignments for a specific NUMA node.

        Args:
            numa_node_id (str): The NUMA node ID (e.g., "0", "1")

        Returns:
            int: Number of assignments for the NUMA node

        Raises:
            ValueError: if machine_state is not defined or numa_node_id not found
        """
        if not self.machine_state:
            raise ValueError("Machine state is not defined for this MemoryManagerStateObject")
        if numa_node_id not in self.machine_state:
            raise ValueError(f"{numa_node_id} is not a valid NUMA node ID in the machine state")

        return self.machine_state[numa_node_id].get("numberOfAssignments", 0)

    def get_numa_node_memory_info(self, numa_node_id: str, memory_type: str = "memory") -> MemoryInfoObject:
        """
        Get memory information for a specific NUMA node and memory type.

        Args:
            numa_node_id (str): The NUMA node ID (e.g., "0", "1")
            memory_type (str): Type of memory ("memory", "hugepages-1Gi", "hugepages-2Mi")

        Returns:
            MemoryInfoObject: Typed memory information object with total, system_reserved,
                allocatable, reserved, and free memory values

        Raises:
            ValueError: if machine_state is not defined, numa_node_id not found,
                memory_type is invalid, or memory_type not found in the memory map
        """
        if memory_type not in self.VALID_MEMORY_TYPES:
            raise ValueError(f"Invalid memory_type '{memory_type}'. Must be one of {self.VALID_MEMORY_TYPES}")

        if not self.machine_state:
            raise ValueError("Machine state is not defined for this MemoryManagerStateObject")
        if numa_node_id not in self.machine_state:
            raise ValueError(f"{numa_node_id} is not a valid NUMA node ID in the machine state")

        memory_map = self.machine_state[numa_node_id].get("memoryMap", {})
        if memory_type not in memory_map:
            raise ValueError(f"{memory_type} is not found in the memory map for NUMA node {numa_node_id}")

        raw_memory_info = memory_map[memory_type]

        # Create typed MemoryInfoObject from raw dict
        memory_info = MemoryInfoObject()
        memory_info.set_total(raw_memory_info.get("total", 0))
        memory_info.set_system_reserved(raw_memory_info.get("systemReserved", 0))
        memory_info.set_allocatable(raw_memory_info.get("allocatable", 0))
        memory_info.set_reserved(raw_memory_info.get("reserved", 0))
        memory_info.set_free(raw_memory_info.get("free", 0))

        return memory_info

    def get_numa_node_reserved_memory(self, numa_node_id: str, memory_type: str = "memory") -> int:
        """
        Get the reserved memory for a specific NUMA node.

        Args:
            numa_node_id (str): The NUMA node ID (e.g., "0", "1")
            memory_type (str): Type of memory ("memory", "hugepages-1Gi", "hugepages-2Mi")

        Returns:
            int: Reserved memory in bytes

        Raises:
            ValueError: if machine_state is not defined, numa_node_id not found, or memory_type not found
        """
        memory_info = self.get_numa_node_memory_info(numa_node_id, memory_type)
        return memory_info.get_reserved()

    def get_numa_node_free_memory(self, numa_node_id: str, memory_type: str = "memory") -> int:
        """
        Get the free memory for a specific NUMA node.

        Args:
            numa_node_id (str): The NUMA node ID (e.g., "0", "1")
            memory_type (str): Type of memory ("memory", "hugepages-1Gi", "hugepages-2Mi")

        Returns:
            int: Free memory in bytes

        Raises:
            ValueError: if machine_state is not defined, numa_node_id not found, or memory_type not found
        """
        memory_info = self.get_numa_node_memory_info(numa_node_id, memory_type)
        return memory_info.get_free()

    def get_numa_node_cells(self, numa_node_id: str) -> list:
        """
        Get the cells (NUMA node group) a NUMA node belongs to.

        Args:
            numa_node_id (str): The NUMA node ID (e.g., "0", "1")

        Returns:
            list: The NUMA node IDs in the group, e.g. [0, 1] when nodes 0 and 1 are grouped.

        Raises:
            ValueError: if machine_state is not defined or numa_node_id not found
        """
        if not self.machine_state:
            raise ValueError("Machine state is not defined for this MemoryManagerStateObject")
        if numa_node_id not in self.machine_state:
            raise ValueError(f"{numa_node_id} is not a valid NUMA node ID in the machine state")

        return self.machine_state[numa_node_id].get("cells", [])

    def get_pod_numa_affinity(self, pod_uuid: str, container_name: str) -> list:
        """
        Get the NUMA affinity for a specific pod container.

        Args:
            pod_uuid (str): The pod UUID key in entries
            container_name (str): The container name within the pod

        Returns:
            list: List of NUMA node IDs the container is assigned to

        Raises:
            ValueError: if entries are not defined, pod_uuid not found, or container not found
        """
        if not self.entries:
            raise ValueError("Entries are not defined for this MemoryManagerStateObject")
        if pod_uuid not in self.entries:
            raise ValueError(f"{pod_uuid} is not found in the MemoryManagerStateObject entries")

        pod_containers = self.entries[pod_uuid]
        if container_name not in pod_containers:
            raise ValueError(f"{container_name} is not found in pod {pod_uuid}")

        allocations = pod_containers[container_name]
        if not allocations:
            return []

        # Return the numaAffinity from the first allocation (typically there's only one)
        return allocations[0].get("numaAffinity", [])

    def get_pod_memory_size(self, pod_uuid: str, container_name: str) -> int:
        """
        Get the memory size allocated to a specific pod container.

        Args:
            pod_uuid (str): The pod UUID key in entries
            container_name (str): The container name within the pod

        Returns:
            int: Memory size in bytes

        Raises:
            ValueError: if entries are not defined, pod_uuid not found, or container not found
        """
        if not self.entries:
            raise ValueError("Entries are not defined for this MemoryManagerStateObject")
        if pod_uuid not in self.entries:
            raise ValueError(f"{pod_uuid} is not found in the MemoryManagerStateObject entries")

        pod_containers = self.entries[pod_uuid]
        if container_name not in pod_containers:
            raise ValueError(f"{container_name} is not found in pod {pod_uuid}")

        allocations = pod_containers[container_name]
        if not allocations:
            return 0

        # Return the size from the first allocation (typically there's only one)
        return allocations[0].get("size", 0)

    def has_numa_node(self, numa_node_id: str) -> bool:
        """
        Check if a NUMA node exists in the machine state.

        Args:
            numa_node_id (str): The NUMA node ID to check (e.g., "0", "1")

        Returns:
            bool: True if the NUMA node exists, False otherwise
        """
        if not self.machine_state:
            return False
        return numa_node_id in self.machine_state

    def get_numa_node_count(self) -> int:
        """
        Get the total number of NUMA nodes in the machine state.

        Returns:
            int: Number of NUMA nodes
        """
        if not self.machine_state:
            return 0
        return len(self.machine_state)

    def get_total_assignments(self) -> int:
        """
        Get the total number of memory assignments across all NUMA nodes.

        Returns:
            int: Sum of numberOfAssignments across all NUMA nodes
        """
        if not self.machine_state:
            return 0
        return sum(node_info.get("numberOfAssignments", 0) for node_info in self.machine_state.values())

    def __repr__(self) -> str:
        """String representation for debugging."""
        return f"MemoryManagerStateObject(" f"policy={self.policy_name!r}, " f"numa_nodes={self.get_numa_node_count()}, " f"total_assignments={self.get_total_assignments()})"
