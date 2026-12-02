from collections.abc import Iterator
from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.helm.helm_release_keywords import HelmReleaseKeywords

MODULE = "keywords.cloud_platform.helm.helm_release_keywords"


@pytest.fixture(autouse=True)
def _silence_loggers() -> Iterator[None]:
    """Silence the keyword logger, which needs configuration to exist, and fix the kubeconfig export.

    Yields:
        None: for the duration of each test.
    """
    with patch("keywords.base_keyword.get_logger"), patch(f"{MODULE}.export_k8s_config", lambda cmd: f"export KUBECONFIG=/etc/kubernetes/admin.conf;{cmd}"):
        yield


def _keywords(output: list[str] | None = None, return_code: int = 0) -> tuple[HelmReleaseKeywords, NonCallableMagicMock]:
    """Build a HelmReleaseKeywords wired to a stand-in SSH connection.

    Args:
        output (list[str] | None): lines returned by send and send_as_sudo.
        return_code (int): return code reported after each command.

    Returns:
        tuple[HelmReleaseKeywords, NonCallableMagicMock]: the keywords and the SSH stand-in.
    """
    ssh_connection = NonCallableMagicMock()
    ssh_connection.send.return_value = [] if output is None else output
    ssh_connection.send_as_sudo.return_value = [] if output is None else output
    ssh_connection.get_return_code.return_value = return_code
    return HelmReleaseKeywords(ssh_connection), ssh_connection


def test_upgrade_install_defaults_are_unchanged():
    """Existing callers get the same command as before; only the SSH timeout is raised to the Helm default plus a margin."""
    keywords, ssh = _keywords()
    keywords.helm_upgrade_install("rel", "/tmp/chart.tgz", "ns", True)
    ssh.send_as_sudo.assert_called_once_with("source /etc/platform/openrc;helm upgrade --install rel /tmp/chart.tgz -n ns --create-namespace", command_timeout=420, reconnect_timeout=420)


def test_upgrade_install_with_all_options():
    """Version, quoted --set and --set-string values, --wait and --timeout are added; the SSH timeout follows the Helm timeout."""
    keywords, ssh = _keywords()
    keywords.helm_upgrade_install("rel", "oci://h/c", "ns", True, version="0.1.3", set_values={"a.b": "x y"}, set_string_values={"image.tag": "20250101"}, wait=True, timeout=600, as_sudo=False)
    cmd = ssh.send.call_args[0][0]
    assert "export KUBECONFIG=/etc/kubernetes/admin.conf;" in cmd
    assert "export PATH=$PATH:/usr/sbin:/sbin; helm upgrade --install" in cmd
    assert "--version 0.1.3 --set 'a.b=x y' --set-string image.tag=20250101 --wait --timeout 600s" in cmd
    assert ssh.send.call_args.kwargs == {"command_timeout": 720, "reconnect_timeout": 720}
    ssh.send_as_sudo.assert_not_called()


def test_command_that_does_not_finish_raises_instead_of_reading_a_stale_return_code():
    """When the SSH layer gives up and returns no output, the helm call raises even if the last return code was 0."""
    keywords, ssh = _keywords()
    ssh.send.return_value = None
    with pytest.raises(KeywordException, match="did not finish within 420 seconds"):
        keywords.helm_upgrade_install("rel", "oci://h/c", "ns", as_sudo=False)


@pytest.mark.parametrize("timeout", [0, -5, 1.5, "5m", True])
def test_upgrade_install_rejects_a_timeout_that_is_not_positive_whole_seconds(timeout: object):
    """The timeout is a positive whole number of seconds; anything else is rejected before a command is sent."""
    keywords, ssh = _keywords()
    with pytest.raises(ValueError, match="positive whole number of seconds"):
        keywords.helm_upgrade_install("rel", "oci://h/c", "ns", timeout=timeout)
    ssh.send_as_sudo.assert_not_called()


def test_get_helm_list_lists_every_active_state_and_returns_the_output_object():
    """The list uses the Helm 3/4 status filters (no --all) and returns a HelmListOutput to pick releases from."""
    payload = ['[{"name":"machine-operator","namespace":"ns","chart":"machine-operator-0.1.3","app_version":"0.1.0","revision":"2","status":"pending-upgrade"}]\n']
    keywords, ssh = _keywords(payload)
    release = keywords.get_helm_list("ns", as_sudo=False).get_release("machine-operator")
    assert release.get_status() == "pending-upgrade" and release.get_revision() == "2"
    cmd = ssh.send.call_args[0][0]
    assert "helm ls -n ns --deployed --failed --pending --superseded --uninstalling -o json" in cmd
    assert "--all " not in cmd, "Helm 4 has no --all flag for helm ls"


def test_uninstall_default_command_is_unchanged_and_as_sudo_false_runs_as_the_ssh_user():
    """Existing callers get the same root command; as_sudo=False runs helm as the SSH user with KUBECONFIG."""
    keywords, ssh = _keywords()
    keywords.helm_uninstall("stx-rbd-provisioner", "kube-system")
    assert ssh.send_as_sudo.call_args[0][0] == "source /etc/platform/openrc;helm uninstall stx-rbd-provisioner -n kube-system"
    keywords.helm_uninstall("machine-operator", "machine-operator-system", as_sudo=False)
    cmd = ssh.send.call_args[0][0]
    assert "export KUBECONFIG=/etc/kubernetes/admin.conf;" in cmd and "helm uninstall machine-operator -n machine-operator-system" in cmd
