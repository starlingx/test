from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword

# kubectl error when the resource type does not exist, i.e. the kubevirt CRDs are already removed.
MISSING_RESOURCE_TYPE_ERROR = "the server doesn't have a resource type"


class KubectlDeleteVmKeywords(K8sBaseKeyword):
    """Keywords for kubectl delete vm operations."""

    def __init__(self, ssh_connection: SSHConnection, kubeconfig_path: str = None):
        """Initialize delete vm keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
            kubeconfig_path (str, optional): Custom KUBECONFIG path. If None, uses default from config.
        """
        super().__init__(ssh_connection, kubeconfig_path)

    def delete_vm(self, vm_name: str, namespace: str = "default", ignore_not_found: bool = False) -> None:
        """Delete a VirtualMachine resource.

        Args:
            vm_name (str): Name of the VM to delete.
            namespace (str): Namespace of the VM. Defaults to 'default'.
            ignore_not_found (bool): If True, adds --ignore-not-found=true flag. Defaults to False.
        """
        ignore_flag = " --ignore-not-found=true" if ignore_not_found else ""
        cmd = f"kubectl delete vm {vm_name} -n {namespace}{ignore_flag}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

    def delete_vmi(self, vmi_name: str, namespace: str = "default", ignore_not_found: bool = False) -> None:
        """Delete a VirtualMachineInstance resource.

        Args:
            vmi_name (str): Name of the VMI to delete.
            namespace (str): Namespace of the VMI. Defaults to 'default'.
            ignore_not_found (bool): If True, adds --ignore-not-found=true flag. Defaults to False.
        """
        ignore_flag = " --ignore-not-found=true" if ignore_not_found else ""
        cmd = f"kubectl delete vmi {vmi_name} -n {namespace}{ignore_flag}"
        self.ssh_connection.send(self.k8s_config.export(cmd))
        self.validate_success_return_code(self.ssh_connection)

    def cleanup_all_vms(self, all_namespaces: bool = False, namespace: str = "default", wait: bool = True) -> int:
        """Delete all VirtualMachine resources, tolerating already-removed kubevirt CRDs.

        Intended for cleanup: having no VMs is a no-op (--ignore-not-found), and a missing
        'vm' resource type (kubevirt CRDs already removed) is logged and returned rather
        than raised. Any other failure fails the return-code validation.

        Args:
            all_namespaces (bool): If True, delete across all namespaces (adds --all-namespaces).
                When False, delete only within ``namespace``. Defaults to False.
            namespace (str): Namespace to delete in when all_namespaces is False. Defaults to 'default'.
            wait (bool): If False, adds --wait=false so the call returns without blocking on
                finalizers. Defaults to True.

        Returns:
            int: The return code of the delete command.
        """
        return self._cleanup_all("vm", all_namespaces, namespace, wait)

    def cleanup_all_vmis(self, all_namespaces: bool = False, namespace: str = "default", wait: bool = True) -> int:
        """Delete all VirtualMachineInstance resources, tolerating already-removed kubevirt CRDs.

        Intended for cleanup: having no VMIs is a no-op (--ignore-not-found), and a missing
        'vmi' resource type (kubevirt CRDs already removed) is logged and returned rather
        than raised. Any other failure fails the return-code validation.

        Args:
            all_namespaces (bool): If True, delete across all namespaces (adds --all-namespaces).
                When False, delete only within ``namespace``. Defaults to False.
            namespace (str): Namespace to delete in when all_namespaces is False. Defaults to 'default'.
            wait (bool): If False, adds --wait=false so the call returns without blocking on
                finalizers. Defaults to True.

        Returns:
            int: The return code of the delete command.
        """
        return self._cleanup_all("vmi", all_namespaces, namespace, wait)

    def _cleanup_all(self, resource_type: str, all_namespaces: bool, namespace: str, wait: bool) -> int:
        """Delete all resources of a kubevirt type, tolerating only a missing resource type.

        Shared implementation for cleanup_all_vms and cleanup_all_vmis. The only tolerated
        failure is kubectl reporting that the resource type does not exist (kubevirt CRDs
        already removed); any other non-zero return code (connection, permissions, ...)
        fails the return-code validation.

        Args:
            resource_type (str): kubectl resource type to delete ('vm' or 'vmi').
            all_namespaces (bool): If True, delete across all namespaces (adds --all-namespaces).
            namespace (str): Namespace to delete in when all_namespaces is False.
            wait (bool): If False, adds --wait=false so the call returns without blocking on finalizers.

        Returns:
            int: The return code of the delete command (0, or non-zero only for the tolerated
                missing resource type).
        """
        scope = " --all-namespaces" if all_namespaces else f" -n {namespace}"
        wait_flag = "" if wait else " --wait=false"
        cmd = f"kubectl delete {resource_type} --all{scope} --ignore-not-found=true{wait_flag}"
        output = self.ssh_connection.send(self.k8s_config.export(cmd))
        rc = self.ssh_connection.get_return_code()
        output_text = "\n".join(output) if isinstance(output, list) else (output or "")
        if rc != 0 and MISSING_RESOURCE_TYPE_ERROR in output_text:
            get_logger().log_info(f"No '{resource_type}' resource type on the cluster (kubevirt CRDs already removed); nothing to delete")
            return rc
        self.validate_success_return_code(self.ssh_connection)
        return rc
