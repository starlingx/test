"""Unit tests for KubectlGetVmKeywords.wait_for_vm_and_vmi_running.

The keyword composes the existing VM/VMI waits; these tests check it calls them in
order with the given name, namespace and timeouts, and reuses its own kubeconfig.
"""

from unittest.mock import MagicMock, NonCallableMagicMock, call, patch

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.vm.kubectl_get_vm_keywords import KubectlGetVmKeywords

VM_KEYWORDS_MODULE = "keywords.k8s.vm.kubectl_get_vm_keywords"


@patch("keywords.base_keyword.get_logger")
def test_wait_for_vm_and_vmi_running(mock_get_logger) -> None:
    """VM Running, then VMI Running, then VMI ready, each with its own timeout."""
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    keywords = KubectlGetVmKeywords(ssh_connection, kubeconfig_path="/tmp/fake-kubeconfig")
    order = MagicMock()
    with patch.object(KubectlGetVmKeywords, "wait_for_vm_status", order.vm_status), patch(f"{VM_KEYWORDS_MODULE}.KubectlGetVmiKeywords") as vmi_class:
        vmi_class.return_value.wait_for_vmi_status = order.vmi_status
        vmi_class.return_value.wait_for_vmi_ready = order.vmi_ready
        keywords.wait_for_vm_and_vmi_running("vm-a", namespace="ns", vm_timeout=11, vmi_timeout=22, ready_timeout=33)

    vmi_class.assert_called_once_with(ssh_connection, "/tmp/fake-kubeconfig")
    assert order.method_calls == [
        call.vm_status("vm-a", "Running", namespace="ns", timeout=11),
        call.vmi_status("vm-a", "Running", namespace="ns", timeout=22),
        call.vmi_ready("vm-a", namespace="ns", timeout=33),
    ]


@patch("keywords.base_keyword.get_logger")
def test_wait_for_vm_and_vmi_running_defaults(mock_get_logger) -> None:
    """Defaults: namespace 'default', VM 600 s, VMI 300 s, ready 300 s."""
    keywords = KubectlGetVmKeywords(NonCallableMagicMock(spec=SSHConnection), kubeconfig_path="/tmp/fake-kubeconfig")
    with patch.object(KubectlGetVmKeywords, "wait_for_vm_status") as vm_status, patch(f"{VM_KEYWORDS_MODULE}.KubectlGetVmiKeywords") as vmi_class:
        keywords.wait_for_vm_and_vmi_running("vm-b")

    vm_status.assert_called_once_with("vm-b", "Running", namespace="default", timeout=600)
    vmi_class.return_value.wait_for_vmi_status.assert_called_once_with("vm-b", "Running", namespace="default", timeout=300)
    vmi_class.return_value.wait_for_vmi_ready.assert_called_once_with("vm-b", namespace="default", timeout=300)
