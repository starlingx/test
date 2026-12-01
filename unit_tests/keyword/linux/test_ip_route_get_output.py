"""Route lookup parsing and the keyword that runs it."""

from unittest.mock import NonCallableMock, patch

import pytest

from keywords.linux.ip.ip_route_keywords import IPRouteKeywords
from keywords.linux.ip.object.ip_route_get_output import IPRouteGetOutput

REMOTE = "192.168.206.3 dev enp6s19 src 192.168.206.2 uid 42425 \n    cache "
LOCAL = "local 192.168.206.3 dev lo table local src 192.168.206.3 uid 42425 \n    cache <local> "
REMOTE_V6 = "fd00::3 dev enp6s19 proto kernel src fd00::2 metric 256 pref medium"


def test_a_remote_route_names_its_interface_and_source():
    """The interface and the source address come from the dev and src fields."""
    route = IPRouteGetOutput(REMOTE)
    assert (route.get_interface(), route.get_source(), route.is_local()) == ("enp6s19", "192.168.206.2", False)


def test_a_local_destination_is_reported_as_local():
    """An address of this host is delivered through lo and has no wire."""
    route = IPRouteGetOutput(LOCAL)
    assert (route.get_interface(), route.is_local()) == ("lo", True)


def test_an_ipv6_route_is_parsed():
    """The IPv6 route format has the same fields."""
    route = IPRouteGetOutput(REMOTE_V6)
    assert (route.get_interface(), route.get_source(), route.is_local()) == ("enp6s19", "fd00::2", False)


def test_output_without_a_device_is_rejected():
    """Text that is not a route is never read as one."""
    with pytest.raises(ValueError, match="No outgoing device"):
        IPRouteGetOutput("RTNETLINK answers: Network is unreachable")


def test_str_describes_the_route():
    """Logs show the device, the source and whether it is local."""
    assert str(IPRouteGetOutput(REMOTE)) == "dev enp6s19 src 192.168.206.2 local=False"


@pytest.mark.parametrize("destination,command", [("192.168.206.3", "ip -4 route get 192.168.206.3"), ("fd00::3", "ip -6 route get fd00::3")])
def test_get_route_uses_the_family_of_the_destination(destination, command):
    """The command carries the address family, and the output is parsed."""
    connection = NonCallableMock()
    connection.send.return_value = [REMOTE + "\n"]
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        route = IPRouteKeywords(connection).get_route(destination)
    connection.send.assert_called_once_with(command)
    assert route.get_interface() == "enp6s19"


def test_get_route_quotes_an_ipv6_scope_id():
    """An IPv6 scope id may hold any characters, so the address reaches the shell as one quoted word."""
    connection = NonCallableMock()
    connection.send.return_value = [REMOTE + "\n"]
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        IPRouteKeywords(connection).get_route("fd00::3%x;id")
    connection.send.assert_called_once_with("ip -6 route get 'fd00::3%x;id'")


def test_get_route_rejects_anything_that_is_not_an_address():
    """Only an IP address reaches the shell."""
    connection = NonCallableMock()
    with patch("keywords.base_keyword.get_logger"), pytest.raises(ValueError):
        IPRouteKeywords(connection).get_route("1.2.3.4; reboot")
    connection.send.assert_not_called()
