"""Unit tests for EtcdMtlsProbeKeywords.probe_health_endpoint, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.etcd.etcd_mtls_probe_keywords import EtcdMtlsProbeKeywords


def build_keywords(output: str) -> EtcdMtlsProbeKeywords:
    """Build the keywords with a non-callable mocked SSH connection that returns the given curl output.

    Args:
        output (str): the value the mocked send() returns.

    Returns:
        EtcdMtlsProbeKeywords: the keywords under test.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = output
    ssh_connection.get_return_code.return_value = 0
    return EtcdMtlsProbeKeywords(ssh_connection)


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_successful_probe_reports_http_code_and_zero_exit(mock_base_logger, mock_logger):
    """A completed request reports its HTTP code and curl exit status 0."""
    result = build_keywords("200 curl_exit=0\n").probe_health_endpoint("https://192.168.206.1:2379")
    assert (result.get_http_code(), result.get_curl_exit_code()) == ("200", 0)


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_tls_rejection_reports_no_http_code_and_the_curl_error(mock_base_logger, mock_logger):
    """A rejected TLS handshake reports HTTP code 000 and the curl error, not a fallback token."""
    result = build_keywords(["000 curl_exit=56\n", "sysadmin@controller-0:~$ "]).probe_health_endpoint("https://192.168.206.1:2379")
    assert (result.get_http_code(), result.get_curl_exit_code()) == ("000", 56)


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_unreadable_output_raises(mock_base_logger, mock_logger):
    """An output without the curl result is reported as an error instead of being treated as a rejection."""
    with pytest.raises(KeywordException, match="Could not read the curl result"):
        build_keywords("bash: curl: command not found\n").probe_health_endpoint("https://192.168.206.1:2379")


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_tls_options_are_built_from_typed_parameters_and_quoted(mock_base_logger, mock_logger):
    """The certificate paths are separate parameters, and each value is quoted for the shell."""
    keywords = build_keywords("200 curl_exit=0\n")
    keywords.probe_health_endpoint("https://[fd01::2]:2379", ca_cert_path="/etc/etcd/ca.crt", client_cert_path="/tmp/a b.crt", client_key_path="/tmp/key; reboot")
    command = keywords.ssh_connection.send.call_args.args[0]
    assert "--cacert /etc/etcd/ca.crt" in command
    assert "--cert '/tmp/a b.crt'" in command
    assert "--key '/tmp/key; reboot'" in command
    assert "'https://[fd01::2]:2379/health'" in command


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_probe_uses_tls_only_for_an_https_url(mock_base_logger, mock_logger):
    """The result remembers whether the probed url used TLS, because that decides how the exit status is read."""
    keywords = build_keywords("000 curl_exit=56\n")
    assert keywords.probe_health_endpoint("https://192.168.206.1:2379").is_rejected_by_server() is True
    assert keywords.probe_health_endpoint("http://192.168.206.1:2379").is_rejected_by_server() is False


@patch("keywords.cloud_platform.etcd.etcd_mtls_probe_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_sudo_is_used_only_when_requested(mock_base_logger, mock_logger):
    """curl runs through sudo only for the probe that needs to read the root only client key."""
    keywords = build_keywords("200 curl_exit=0\n")
    keywords.ssh_connection.send_as_sudo.return_value = "200 curl_exit=0\n"
    keywords.probe_health_endpoint("https://192.168.206.1:2379", use_sudo=True)
    keywords.ssh_connection.send_as_sudo.assert_called_once()
    keywords.ssh_connection.send.assert_not_called()
