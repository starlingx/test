"""Unit tests for the EtcdKeywords parsing and return-code handling, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.etcd.etcd_keywords import EtcdKeywords


def build_mock_ssh_connection(output: str, return_code: int = 0) -> NonCallableMagicMock:
    """Build a non-callable mocked SSH connection.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Args:
        output (str): the value that the mocked send_as_sudo() and send_as_sudo_non_interactive() return.
        return_code (int): the return code the mocked connection reports.

    Returns:
        NonCallableMagicMock: the mocked SSH connection.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send_as_sudo.return_value = output
    ssh_connection.send_as_sudo_non_interactive.return_value = output
    ssh_connection.get_return_code.return_value = return_code
    return ssh_connection


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_put_validates_the_return_code(mock_base_logger, mock_logger):
    """put returns nothing on success and fails on a non zero return code."""
    assert EtcdKeywords(build_mock_ssh_connection("OK\n")).put("/key", "value") is None
    with patch.object(EtcdKeywords, "validate_success_return_code", side_effect=KeywordException("rc 1")):
        with pytest.raises(KeywordException):
            EtcdKeywords(build_mock_ssh_connection("Error: context deadline exceeded\n", return_code=1)).put("/key", "value")


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_put_allow_errors_returns_the_etcdctl_error(mock_base_logger, mock_logger):
    """A failed write returns the etcdctl error text instead of raising, so a negative test can check it."""
    keywords = EtcdKeywords(build_mock_ssh_connection("Error: context deadline exceeded\n", return_code=1))
    assert keywords.put_allow_errors("/key", "value") == "Error: context deadline exceeded"


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_get_returns_the_decoded_value_and_ignores_the_prompt(mock_base_logger, mock_logger):
    """get decodes the value of the json document and ignores the shell prompt that follows it."""
    output = '{"header":{"revision":10},"kvs":[{"key":"L2tleQ==","value":"c3dhY3Qtc3Vydml2YWwtMQ=="}],"count":1}\nsysadmin@controller-0:~$'
    assert EtcdKeywords(build_mock_ssh_connection(output)).get("/key") == "swact-survival-1"


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_get_returns_none_for_a_missing_key(mock_base_logger, mock_logger):
    """A key that does not exist is reported as None, not as an empty string."""
    assert EtcdKeywords(build_mock_ssh_connection('{"header":{"revision":10}}\n')).get("/key") is None


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_get_fails_when_the_output_has_no_json_document(mock_base_logger, mock_logger):
    """An unreadable answer is an error, not a missing key."""
    with pytest.raises(KeywordException):
        EtcdKeywords(build_mock_ssh_connection("Error: dial tcp: connection refused")).get("/key")


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_delete_returns_the_deleted_count(mock_base_logger, mock_logger):
    """delete returns the number of keys that etcdctl reports as deleted, 0 when the field is left out."""
    assert EtcdKeywords(build_mock_ssh_connection('{"header":{"revision":11},"deleted":1}\n')).delete("/key") == 1
    assert EtcdKeywords(build_mock_ssh_connection('{"header":{"revision":11}}\n')).delete("/key") == 0


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_healthy_endpoint_count_counts_only_healthy_endpoints(mock_base_logger, mock_logger):
    """Only the endpoints that etcd reports healthy are counted."""
    health = '[{"endpoint":"https://a:2379","health":true,"took":"1ms"},{"endpoint":"https://b:2379","health":false,"error":"timeout"}]'
    keywords = EtcdKeywords(build_mock_ssh_connection(health, return_code=1))
    assert keywords.get_healthy_endpoint_count() == 1


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_healthy_endpoint_count_raises_when_health_cannot_be_read(mock_base_logger, mock_logger):
    """An unreadable health answer is an error, so that the wait function decides whether to retry."""
    keywords = EtcdKeywords(build_mock_ssh_connection("Error: dial tcp: connection refused", return_code=1))
    with pytest.raises(KeywordException):
        keywords.get_healthy_endpoint_count()


def test_build_endpoints_adds_scheme_and_client_port():
    """Each address becomes an https client url on the etcd client port, with an IPv6 address in brackets."""
    assert EtcdKeywords.build_endpoints(["192.168.206.1", "fd00::1"]) == ["https://192.168.206.1:2379", "https://[fd00::1]:2379"]


ETCDCTL_CLIENT_WARNING = '{"level":"warn","caller":"v3@v3.6.9/retry_interceptor.go:68","target":"etcd-endpoints://0xc0/[fd01::3]:2379","error":"connection refused"}\n'


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_endpoint_health_is_read_after_the_client_warning_of_a_down_endpoint(mock_base_logger, mock_logger):
    """The client warning that etcdctl prints before the document for a down endpoint, with its '@' and '[', is skipped."""
    health = '[{"endpoint":"https://a:2379","health":true,"took":"1ms"},{"endpoint":"https://[fd01::3]:2379","health":false,"error":"context deadline exceeded"}]\n'
    keywords = EtcdKeywords(build_mock_ssh_connection(ETCDCTL_CLIENT_WARNING + health + "Error: unhealthy cluster\n", return_code=1))
    assert keywords.get_healthy_endpoint_count() == 1


@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_etcdctl_runs_through_the_non_interactive_sudo_path_with_stderr_kept(mock_base_logger, mock_logger):
    """etcdctl is not run through the interactive sudo path, which stops reading at the first '@', and its stderr is kept."""
    ssh_connection = build_mock_ssh_connection('{"header":{"revision":1},"deleted":1}\n')
    EtcdKeywords(ssh_connection).delete("/key")
    ssh_connection.send_as_sudo.assert_not_called()
    command = ssh_connection.send_as_sudo_non_interactive.call_args.args[0]
    assert command.startswith("sh -c ")
    assert command.endswith(" 2>&1'")


@pytest.mark.parametrize("error", ["Error: context deadline exceeded", "Error: etcdserver: no leader", "Error: etcdserver: request timed out"])
@patch("framework.validation.validation.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_put_expecting_quorum_loss_accepts_the_quorum_errors(mock_base_logger, mock_logger, mock_validation_logger, error):
    """A write that etcdctl rejects with a timeout or a lost leader is accepted as a quorum loss, and the error is returned."""
    keywords = EtcdKeywords(build_mock_ssh_connection(error + "\n", return_code=1))
    assert keywords.put_expecting_quorum_loss("/key", "value") == error


@pytest.mark.parametrize("output", ["OK", "Error: etcdserver: permission denied", "Error: connection refused"])
@patch("framework.validation.validation.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_put_expecting_quorum_loss_fails_for_a_committed_or_unrelated_failed_write(mock_base_logger, mock_logger, mock_validation_logger, output):
    """A committed write, or a write that failed for another reason, does not pass as a quorum loss."""
    keywords = EtcdKeywords(build_mock_ssh_connection(output + "\n", return_code=0 if output == "OK" else 1))
    with pytest.raises(Exception):
        keywords.put_expecting_quorum_loss("/key", "value")
