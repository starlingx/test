"""Unit tests for KubectlDeleteVmKeywords.cleanup_all_vms / cleanup_all_vmis.

Only kubectl's missing-resource-type error (kubevirt CRDs already removed) is tolerated;
success returns 0 and any other non-zero return code fails the return-code validation.
"""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.k8s.vm.kubectl_delete_vm_keywords import KubectlDeleteVmKeywords


def build_mock_ssh_connection(output: str, return_code: int) -> NonCallableMagicMock:
    """Build a non-callable mocked SSH connection returning the given output and return code.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps
    callable attributes with its keyword-logging hook.

    Args:
        output (str): Output returned by send().
        return_code (int): Value returned by get_return_code().

    Returns:
        NonCallableMagicMock: The mocked SSH connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    ssh_connection.get_return_code.return_value = return_code
    return ssh_connection


@pytest.mark.parametrize("method, resource_type", [("cleanup_all_vms", "vm"), ("cleanup_all_vmis", "vmi")])
@patch("keywords.k8s.vm.kubectl_delete_vm_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_cleanup_all_success(mock_base_logger, mock_logger, method: str, resource_type: str) -> None:
    """A successful delete returns 0 and sends the all-namespaces, ignore-not-found command."""
    ssh_connection = build_mock_ssh_connection("No resources found", 0)
    keywords = KubectlDeleteVmKeywords(ssh_connection, kubeconfig_path="/tmp/fake-kubeconfig")

    assert getattr(keywords, method)(all_namespaces=True, wait=False) == 0
    sent = ssh_connection.send.call_args.args[0]
    assert f"kubectl delete {resource_type} --all --all-namespaces --ignore-not-found=true --wait=false" in sent


@pytest.mark.parametrize("method, resource_type", [("cleanup_all_vms", "vm"), ("cleanup_all_vmis", "vmi")])
@patch("keywords.k8s.vm.kubectl_delete_vm_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_cleanup_all_tolerates_missing_resource_type(mock_base_logger, mock_logger, method: str, resource_type: str) -> None:
    """A missing resource type (kubevirt CRDs removed) is returned, not raised."""
    ssh_connection = build_mock_ssh_connection(f'error: the server doesn\'t have a resource type "{resource_type}"', 1)
    keywords = KubectlDeleteVmKeywords(ssh_connection, kubeconfig_path="/tmp/fake-kubeconfig")

    assert getattr(keywords, method)(all_namespaces=True, wait=False) == 1


@pytest.mark.parametrize("output", ["The connection to the server 10.0.0.1:6443 was refused", 'Error from server (Forbidden): virtualmachines.kubevirt.io is forbidden: User "x" cannot delete'])
@patch("keywords.k8s.vm.kubectl_delete_vm_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_cleanup_all_fails_on_other_errors(mock_base_logger, mock_logger, output: str) -> None:
    """Any other non-zero return code (connection, permissions) fails the validation."""
    ssh_connection = build_mock_ssh_connection(output, 1)
    keywords = KubectlDeleteVmKeywords(ssh_connection, kubeconfig_path="/tmp/fake-kubeconfig")

    with pytest.raises(AssertionError, match="Return code was 1"):
        keywords.cleanup_all_vms(all_namespaces=True, wait=False)
