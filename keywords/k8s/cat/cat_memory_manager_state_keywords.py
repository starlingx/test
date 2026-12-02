"""
Keywords for reading and parsing Kubernetes kubelet memory manager state.

This module provides SSH-based access to the memory_manager_state file which tracks
NUMA node memory allocations for pods under the Static memory manager policy.
"""

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.k8s.cat.object.memory_manager_state_output import MemoryManagerStateOutput


class CatMemoryManagerStateKeywords(BaseKeyword):
    """Keywords for reading kubelet memory manager state."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize CatMemoryManagerStateKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_memory_manager_state(self) -> MemoryManagerStateOutput:
        """
        Get the content of /var/lib/kubelet/memory_manager_state.

        Reads the memory manager state file using sudo cat and parses the JSON.
        Handles sshpass connections where the output may include a Password:
        prefix before the JSON content.

        Returns:
            MemoryManagerStateOutput: Parsed memory manager state object.

        Raises:
            ValueError: If JSON content cannot be found in the command output.
        """
        command_output = self.ssh_connection.send_as_sudo("cat /var/lib/kubelet/memory_manager_state")
        self.validate_success_return_code(self.ssh_connection)

        # Command output is a list of two entries, the first one is the content of the file,
        # with the prompt, and the second one is the prompt again.
        # e.g. [0] = { some JSON }prompt     [1] = prompt
        # When accessed via sshpass, the output may include "Password: " prefix before the JSON.
        memory_manager_state_output = command_output[0]

        first_brace_index = memory_manager_state_output.find("{")
        last_brace_index = memory_manager_state_output.rfind("}")

        if first_brace_index == -1 or last_brace_index == -1:
            raise ValueError(f"Unable to find JSON content in memory manager state output: {memory_manager_state_output!r}")

        memory_manager_state_output = memory_manager_state_output[first_brace_index : last_brace_index + 1]

        # Log extracted content for debugging
        get_logger().log_debug(f"Extracted memory manager state JSON: {memory_manager_state_output[:200]}..." if len(memory_manager_state_output) > 200 else memory_manager_state_output)

        return MemoryManagerStateOutput(memory_manager_state_output)
