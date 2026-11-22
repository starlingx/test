"""Unit tests for the etcd endpoint health wait, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.etcd.etcd_keywords import EtcdKeywords


def build_keywords() -> EtcdKeywords:
    """Build etcd keywords on a non-callable mocked SSH connection.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook.

    Returns:
        EtcdKeywords: keywords built on the mocked connection.
    """
    return EtcdKeywords(NonCallableMagicMock(spec=SSHConnection))


@patch("framework.validation.validation.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_keywords.time.sleep")
@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_wait_retries_after_a_failed_health_read(mock_base_logger, mock_logger, mock_sleep, mock_validation_logger):
    """A failure to read the health is retried, and the healthy count is returned once it is reached."""
    keywords = build_keywords()
    with patch.object(EtcdKeywords, "get_healthy_endpoint_count", side_effect=[KeywordException("no output"), 3]):
        assert keywords.wait_for_healthy_endpoints(3, timeout=60, polling_interval=1) == 3


@patch("framework.validation.validation.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_keywords.time.sleep")
@patch("keywords.cloud_platform.etcd.etcd_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_wait_fails_with_the_last_count_on_timeout(mock_base_logger, mock_logger, mock_sleep, mock_validation_logger):
    """On timeout the failure reports the last healthy count."""
    keywords = build_keywords()
    with patch.object(EtcdKeywords, "get_healthy_endpoint_count", return_value=1):
        with pytest.raises(AssertionError, match="but 1 were healthy"):
            keywords.wait_for_healthy_endpoints(3, timeout=0, polling_interval=1)
