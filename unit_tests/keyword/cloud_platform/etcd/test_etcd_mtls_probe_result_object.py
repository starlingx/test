"""Unit tests for EtcdMtlsProbeResultObject.is_rejected_by_server and is_plain_http_refused."""

import pytest

from keywords.cloud_platform.etcd.objects.etcd_mtls_probe_result_object import EtcdMtlsProbeResultObject


@pytest.mark.parametrize("curl_exit_code", [35, 58])
def test_tls_failures_are_rejections(curl_exit_code):
    """A failed TLS handshake or a problem with the presented client certificate is a rejection by the server."""
    assert EtcdMtlsProbeResultObject("000", curl_exit_code).is_rejected_by_server() is True


def test_receive_failure_is_a_rejection_only_with_tls():
    """Exit status 56 is the TLS 1.3 alert of a missing client certificate with TLS, and a plain network failure without it."""
    assert EtcdMtlsProbeResultObject("000", 56, uses_tls=True).is_rejected_by_server() is True
    assert EtcdMtlsProbeResultObject("000", 56, uses_tls=False).is_rejected_by_server() is False


@pytest.mark.parametrize("curl_exit_code", [7, 28, 52, 55])
def test_unreachable_or_ambiguous_failures_are_not_rejections(curl_exit_code):
    """A refused connection, a timeout, an empty reply or a send failure can be a network problem, so mTLS enforcement is not proven."""
    assert EtcdMtlsProbeResultObject("000", curl_exit_code).is_rejected_by_server() is False


@pytest.mark.parametrize(("http_code", "rejected"), [("400", True), ("401", True), ("403", True), ("200", False)])
def test_http_level_refusal_is_a_rejection(http_code, rejected):
    """A completed request is a rejection only when the server answered with a refusal code."""
    assert EtcdMtlsProbeResultObject(http_code, 0).is_rejected_by_server() is rejected


@pytest.mark.parametrize("curl_exit_code", [52, 56])
def test_plain_http_is_refused_when_the_server_closes_the_connection(curl_exit_code):
    """A TLS only port closes or resets a plain HTTP connection, which is a refusal once the endpoint is known to be reachable."""
    assert EtcdMtlsProbeResultObject("000", curl_exit_code, uses_tls=False).is_plain_http_refused() is True


@pytest.mark.parametrize("curl_exit_code", [7, 28])
def test_plain_http_to_an_unreachable_endpoint_is_not_a_refusal(curl_exit_code):
    """A refused connection or a timeout means the endpoint is not reachable, which must not pass as a refusal."""
    assert EtcdMtlsProbeResultObject("000", curl_exit_code, uses_tls=False).is_plain_http_refused() is False


@pytest.mark.parametrize(("http_code", "refused"), [("400", True), ("403", True), ("200", False)])
def test_plain_http_is_refused_by_an_http_refusal_code_only(http_code, refused):
    """A plain HTTP request that completes is refused only with a refusal code, and served with 200."""
    assert EtcdMtlsProbeResultObject(http_code, 0, uses_tls=False).is_plain_http_refused() is refused


def test_a_tls_probe_is_never_a_plain_http_refusal():
    """The plain HTTP check does not apply to a probe that used TLS."""
    assert EtcdMtlsProbeResultObject("000", 52, uses_tls=True).is_plain_http_refused() is False
