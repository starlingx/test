from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.vm.kubectl_get_vmi_keywords import KubectlGetVmiKeywords


class KubectlGetVmKeywords(K8sBaseKeyword):
    """Keywords for kubectl get vm operations."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """Initialize the KubectlGetVmKeywords class.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def get_vm_status(self, vm_name: str, namespace: str = "default") -> str:
        """Get VM printable status using kubectl.

        Args:
            vm_name (str): Name of the VM.
            namespace (str): Namespace of the VM. Defaults to 'default'.

        Returns:
            str: VM status string.
        """
        cmd = f"kubectl get vm {vm_name} -n {namespace} -o jsonpath='{{.status.printableStatus}}'"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return output[0] if output else ""

    def get_vm_cpu_field(self, vm_name: str, field: str, namespace: str = "default") -> str:
        """Get a CPU topology field from the VM domain spec using kubectl.

        Reads spec.template.spec.domain.cpu.<field> (for example 'cores',
        'sockets' or 'threads') so callers can confirm a resize applied.

        Args:
            vm_name (str): Name of the VM.
            field (str): CPU topology field under spec.template.spec.domain.cpu
                (e.g. 'cores', 'sockets', 'threads'). Any domain.cpu.* key is
                valid, so no allowlist is enforced.
            namespace (str): Namespace of the VM. Defaults to 'default'.

        Returns:
            str: The CPU field value as a string. An unset field returns an
                empty string; an unknown or misspelled field also returns an
                empty string (jsonpath yields no match), so callers cannot tell
                the two apart from the return value alone.
        """
        cmd = f"kubectl get vm {vm_name} -n {namespace} -o jsonpath='{{.spec.template.spec.domain.cpu.{field}}}'"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return output[0] if output else ""

    def get_vm_memory(self, vm_name: str, namespace: str = "default") -> str:
        """Get the VM memory request from the domain spec using kubectl.

        Reads spec.template.spec.domain.resources.requests.memory so callers can
        confirm a memory resize applied.

        Args:
            vm_name (str): Name of the VM.
            namespace (str): Namespace of the VM. Defaults to 'default'.

        Returns:
            str: The memory request value (e.g. '4Gi'), or empty string if unset.
        """
        cmd = f"kubectl get vm {vm_name} -n {namespace} -o jsonpath='{{.spec.template.spec.domain.resources.requests.memory}}'"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return output[0] if output else ""

    def wait_for_vm_status(self, vm_name: str, expected_status: str = "Running", namespace: str = "default", timeout: int = 60, poll_interval: int = 5) -> None:
        """Wait for VM to reach expected status.

        Args:
            vm_name (str): Name of the VM.
            expected_status (str): Expected VM status. Defaults to 'Running'.
            namespace (str): Namespace of the VM. Defaults to 'default'.
            timeout (int): Maximum time to wait in seconds. Defaults to 60.
            poll_interval (int): Time between checks in seconds. Defaults to 5.

        Raises:
            TimeoutError: If VM doesn't reach expected status within timeout.
        """
        # Polls VM printableStatus until it matches the expected status.
        # Fails fast if VM enters an error state.
        validate_equals_with_retry(
            function_to_execute=lambda: self.get_vm_status(vm_name, namespace),
            expected_value=expected_status,
            validation_description=f"VM {vm_name} to reach status {expected_status}",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )

    def wait_for_vm_and_vmi_running(self, vm_name: str, namespace: str = "default", vm_timeout: int = 600, vmi_timeout: int = 300, ready_timeout: int = 300) -> None:
        """Wait for a VM and its VMI to reach Running, and the VMI to become ready.

        The VMI is looked up by the VM's name (KubeVirt names a VM's VMI after the VM),
        using the same kubeconfig as this keyword.

        Args:
            vm_name (str): VirtualMachine (and VMI) name.
            namespace (str): Namespace of the VM. Defaults to 'default'.
            vm_timeout (int): Seconds to wait for the VM to reach Running. Defaults to 600.
            vmi_timeout (int): Seconds to wait for the VMI to reach Running. Defaults to 300.
            ready_timeout (int): Seconds to wait for the VMI to become ready. Defaults to 300.
        """
        self.wait_for_vm_status(vm_name, "Running", namespace=namespace, timeout=vm_timeout)
        kubectl_vmi = KubectlGetVmiKeywords(self.ssh_connection, self.k8s_config.get_kubeconfig_path())
        kubectl_vmi.wait_for_vmi_status(vm_name, "Running", namespace=namespace, timeout=vmi_timeout)
        kubectl_vmi.wait_for_vmi_ready(vm_name, namespace=namespace, timeout=ready_timeout)
