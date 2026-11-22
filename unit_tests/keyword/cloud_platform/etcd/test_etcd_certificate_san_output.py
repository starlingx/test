"""Unit tests for the parsing of the etcd server certificate Subject Alternative Name output."""

from keywords.cloud_platform.etcd.objects.etcd_certificate_san_output import EtcdCertificateSanOutput

SAN_OUTPUT = """X509v3 Subject Alternative Name:
    DNS:localhost, IP Address:192.168.206.1, IP Address:FD01:0:0:0:0:0:0:2, IP Address:127.0.0.1
"""


def test_ip_addresses_are_read_from_the_san_extension():
    """Only the IP Address entries are returned, in the order written in the certificate."""
    output = EtcdCertificateSanOutput(SAN_OUTPUT)
    assert output.get_ip_addresses() == ["192.168.206.1", "FD01:0:0:0:0:0:0:2", "127.0.0.1"]


def test_ip_addresses_are_read_from_a_list_of_lines():
    """The output of the ssh layer, a list of lines, is parsed like the text."""
    output = EtcdCertificateSanOutput(SAN_OUTPUT.splitlines(keepends=True))
    assert output.get_ip_addresses() == ["192.168.206.1", "FD01:0:0:0:0:0:0:2", "127.0.0.1"]


def test_no_ip_addresses_when_the_san_has_only_dns_names():
    """A certificate with only DNS names gives an empty list."""
    assert EtcdCertificateSanOutput("X509v3 Subject Alternative Name:\n    DNS:localhost\n").get_ip_addresses() == []
