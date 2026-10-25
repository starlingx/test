"""Unit tests for the parsing of the HAProxy configuration."""

from keywords.cloud_platform.haproxy.objects.haproxy_config_output import HaproxyConfigOutput

CONFIG = """backend kube-apiserver
    option httpchk GET /readyz
    server controller-0 192.168.206.2:16443 check inter 2000 rise 2 fall 3
    server controller-1 [fd01::3]:16443 check inter 2000
    # server controller-9 192.168.206.9:16443 check
    server broken
"""


def test_only_server_lines_are_parsed():
    """Comments, options and incomplete server lines are not backend servers."""
    servers = HaproxyConfigOutput(CONFIG).get_servers()
    assert [server.get_name() for server in servers] == ["controller-0", "controller-1"]


def test_server_address_port_and_options_are_split():
    """The address, the port and the options are read from the words of the line."""
    server = HaproxyConfigOutput(CONFIG).get_servers()[0]
    assert (server.get_address(), server.get_port()) == ("192.168.206.2", "16443")
    assert server.get_options() == ["check", "inter", "2000", "rise", "2", "fall", "3"]


def test_ipv6_address_loses_its_brackets():
    """An IPv6 address is returned without the brackets that separate it from the port."""
    assert HaproxyConfigOutput(CONFIG).get_servers()[1].get_address() == "fd01::3"


def test_servers_are_selected_by_normalized_address():
    """The servers are selected by their address, and a line that only mentions the address elsewhere is not matched."""
    output = HaproxyConfigOutput(CONFIG)
    assert [server.get_name() for server in output.get_servers_with_addresses(["fd01::3"])] == ["controller-1"]
    assert output.get_servers_with_addresses(["192.168.206.9"]) == []


def test_list_of_lines_is_parsed_like_text():
    """The output of the ssh layer, a list of lines, is parsed like the text."""
    assert len(HaproxyConfigOutput(CONFIG.splitlines(keepends=True)).get_servers()) == 2
