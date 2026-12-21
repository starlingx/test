"""Kernel IPsec state parsing and SPI correlation tests."""

import shlex
import subprocess
from unittest.mock import NonCallableMock, patch

import pytest

from keywords.cloud_platform.security.ipsec_xfrm_keywords import IPsecXfrmKeywords
from keywords.cloud_platform.security.objects.ipsec_policy_sa_output import IPsecPolicySAOutput
from keywords.cloud_platform.security.objects.ipsec_xfrm_state_output import IPsecXfrmStateOutput

TRANSPORT = """src 10.112.0.5 dst 10.112.0.6
\tproto esp spi 0xc5867f64(3313925988) reqid 3(0x00000003) mode transport
\treplay-window 0 seq 0x00000000 flag  (0x00000000)
\taead rfc4106(gcm(aes)) 0x00000000000000000000000000000000000000000000000000000000000000000000000000000000 (160 bits) 128
\tlastused 2026-11-27 13:56:54
\tanti-replay context: seq 0x0, oseq 0x198a, bitmap 0x00000000
\tdir out
\tsel src 10.112.0.5/32 dst 10.112.0.6/32 uid 0
\tlifetime config:
\t  limit: soft (INF)(bytes), hard (INF)(bytes)
\t  limit: soft (INF)(packets), hard (INF)(packets)
\t  expire add: soft 3327(sec), hard 3960(sec)
\t  expire use: soft 0(sec), hard 0(sec)
\tlifetime current:
\t  993576(bytes), 6538(packets)
\t  add 2026-11-27 13:54:13 use 2026-11-27 13:54:13
\tstats:
\t  replay-window 0 replay 0 failed 0
"""
TUNNEL = """src 192.168.206.2 dst 192.168.206.3
\tproto esp spi 0xc82988c1(3358165185) reqid 5(0x00000005) mode tunnel
\treplay-window 0 seq 0x00000000 flag af-unspec (0x00100000)
\taead rfc4106(gcm(aes)) 0x00000000000000000000000000000000000000000000000000000000000000000000000000000000 (160 bits) 128
\tlastused 2026-11-30 14:37:08
\tanti-replay context: seq 0x0, oseq 0x1e, bitmap 0x00000000
\tdir out
\tlifetime config:
\t  limit: soft (INF)(bytes), hard (INF)(bytes)
\t  limit: soft (INF)(packets), hard (INF)(packets)
\t  expire add: soft 3598(sec), hard 3960(sec)
\t  expire use: soft 0(sec), hard 0(sec)
\tlifetime current:
\t  1896(bytes), 30(packets)
\t  add 2026-11-30 14:37:03 use 2026-11-30 14:37:04
\tstats:
\t  replay-window 0 replay 0 failed 0
src 192.168.206.3 dst 192.168.206.2
\tproto esp spi 0xc04e51b1(3226358193) reqid 5(0x00000005) mode tunnel
\treplay-window 32 seq 0x00000000 flag af-unspec (0x00100000)
\taead rfc4106(gcm(aes)) 0x00000000000000000000000000000000000000000000000000000000000000000000000000000000 (160 bits) 128
\tlastused 2026-11-30 14:37:08
\tanti-replay context: seq 0x1e, oseq 0x0, bitmap 0x3fffffff
\tdir in
\tlifetime config:
\t  limit: soft (INF)(bytes), hard (INF)(bytes)
\t  limit: soft (INF)(packets), hard (INF)(packets)
\t  expire add: soft 3583(sec), hard 3960(sec)
\t  expire use: soft 0(sec), hard 0(sec)
\tlifetime current:
\t  2340(bytes), 30(packets)
\t  add 2026-11-30 14:37:03 use 2026-11-30 14:37:04
\tstats:
\t  replay-window 0 replay 0 failed 0
"""
# Output of a standard lab with an IPv6 cluster-host network (keys replaced): no "dir" line.
IPV6_TUNNEL = """src aefd:205::33b4:89d1:72b8:e758 dst aefd:205::1200:da5c:a8cd:401e
\tproto esp spi 0xc4010d9d(3288403357) reqid 6(0x00000006) mode tunnel
\treplay-window 0 seq 0x00000000 flag af-unspec (0x00100000)
\taead rfc4106(gcm(aes)) 0x00000000000000000000000000000000000000000000000000000000000000000000000000000000 (160 bits) 128
\tlastused 2026-12-02 17:03:59
\tanti-replay context: seq 0x0, oseq 0x23, bitmap 0x00000000
\tlifetime config:
\t  limit: soft (INF)(bytes), hard (INF)(bytes)
\t  limit: soft (INF)(packets), hard (INF)(packets)
\t  expire add: soft 3374(sec), hard 3960(sec)
\t  expire use: soft 0(sec), hard 0(sec)
\tlifetime current:
\t  2856(bytes), 35(packets)
\t  add 2026-12-02 17:03:55 use 2026-12-02 17:03:56
\tstats:
\t  replay-window 0 replay 0 failed 0
"""
# UDP-encapsulated (NAT-T) state in the iproute2 format; no lab has produced one yet.
NATT_TUNNEL = TUNNEL.split("src 192.168.206.3")[0].replace("mode tunnel\n", "mode tunnel\n\tencap type espinudp sport 4500 dport 4500 addr 0.0.0.0\n", 1)
SA = "list-sa event {k8s-node-controller-1 {uniqueid=1 state=ESTABLISHED local-host=192.168.206.2 remote-host=192.168.206.3 child-sas {flow-1 {name=tcp_probe_egress uniqueid=9 state=INSTALLED mode=TUNNEL spi-in=c04e51b1 spi-out=c82988c1 local-ts=[10.1.0.0/24[tcp]] remote-ts=[10.2.0.3/32[tcp/18080]] bytes-in=120 packets-in=2 bytes-out=150 packets-out=3}}}}"


def test_transport_state_fields_are_parsed_from_kernel_output():
    """Preserve identity, selector and counters of a real kernel state."""
    state = IPsecXfrmStateOutput(TRANSPORT).get_states()[0]
    assert (state.get_source(), state.get_destination(), state.get_protocol()) == ("10.112.0.5", "10.112.0.6", "esp")
    assert (state.get_spi(), state.get_reqid(), state.get_mode(), state.get_direction()) == (0xC5867F64, 3, "transport", "out")
    assert (state.get_selector_source(), state.get_selector_destination()) == ("10.112.0.5/32", "10.112.0.6/32")
    assert (state.get_byte_count(), state.get_packet_count()) == (993576, 6538)


def test_transport_and_tunnel_states_keep_their_mode():
    """Host-to-host transport states stay distinguishable from policy tunnels."""
    output = IPsecXfrmStateOutput(TRANSPORT + TUNNEL)
    assert [(state.get_spi(), state.get_mode()) for state in output.get_states()] == [(0xC5867F64, "transport"), (0xC82988C1, "tunnel"), (0xC04E51B1, "tunnel")]


def test_ssh_line_list_and_leading_prompt_are_accepted():
    """Line-list output and text before the first state do not change the result."""
    lines = ["[sudo] password for sysadmin:\n"] + [line + "\n" for line in TUNNEL.splitlines()]
    assert len(IPsecXfrmStateOutput(lines).get_states()) == 2


def test_empty_output_has_no_states():
    """An empty read is valid but yields no evidence."""
    output = IPsecXfrmStateOutput("")
    assert output.get_states() == []
    assert not output.has_spi(1)


@pytest.mark.parametrize("missing", ["\tproto esp spi 0xc82988c1(3358165185) reqid 5(0x00000005) mode tunnel\n", "\tlifetime current:\n\t  1896(bytes), 30(packets)\n"])
def test_incomplete_state_is_rejected(missing):
    """A state without identity or counters is not accepted."""
    with pytest.raises(ValueError, match="Incomplete XFRM state"):
        IPsecXfrmStateOutput(TUNNEL.split("src 192.168.206.3")[0].replace(missing, ""))


def test_ipv6_tunnel_state_without_direction_is_parsed():
    """IPv6 outer addresses and a kernel that prints no direction line give a complete state."""
    state = IPsecXfrmStateOutput(IPV6_TUNNEL).get_states()[0]
    assert (state.get_source(), state.get_destination()) == ("aefd:205::33b4:89d1:72b8:e758", "aefd:205::1200:da5c:a8cd:401e")
    assert (state.get_spi(), state.get_reqid(), state.get_mode(), state.get_direction()) == (0xC4010D9D, 6, "tunnel", None)
    assert (state.get_byte_count(), state.get_packet_count()) == (2856, 35)


def test_udp_encapsulated_state_is_parsed_like_plain_esp():
    """The encapsulation line of a NAT-T state does not change its identity or counters."""
    assert IPsecXfrmStateOutput(NATT_TUNNEL).get_states() == IPsecXfrmStateOutput(TUNNEL.split("src 192.168.206.3")[0]).get_states()


def test_state_header_with_trailing_fields_still_starts_a_state():
    """A newer iproute2 printing more fields after the destination does not turn into an empty read."""
    output = IPsecXfrmStateOutput(TUNNEL.replace("src 192.168.206.2 dst 192.168.206.3\n", "src 192.168.206.2 dst 192.168.206.3 if_id 0x7\n", 1))
    assert [state.get_spi() for state in output.get_states()] == [0xC82988C1, 0xC04E51B1]


def test_tunnel_state_has_no_selector():
    """Tunnel states carry no selector line, so selectors are absent rather than invented."""
    state = IPsecXfrmStateOutput(TUNNEL).get_states()[0]
    assert (state.get_selector_source(), state.get_selector_destination()) == (None, None)
    assert (state.get_reqid(), state.get_direction(), state.get_packet_count()) == (5, "out", 30)


def test_state_lookup_requires_exactly_one_spi_match():
    """A missing or duplicated SPI cannot select counters."""
    output = IPsecXfrmStateOutput(TUNNEL)
    assert output.get_state_by_spi(0xC82988C1).get_byte_count() == 1896
    with pytest.raises(ValueError, match="found 0"):
        output.get_state_by_spi(1)
    with pytest.raises(ValueError, match="found 2"):
        IPsecXfrmStateOutput(TUNNEL + TUNNEL).get_state_by_spi(0xC82988C1)


def test_child_sa_outbound_spi_selects_the_matching_kernel_state():
    """The daemon's outbound SPI identifies the sender's outbound kernel state."""
    child = IPsecPolicySAOutput(SA).get_installed_tunnels()[0]
    state = IPsecXfrmStateOutput(TUNNEL).get_state_by_spi(child.get_spi_out())
    assert (state.get_direction(), state.get_source(), state.get_destination()) == ("out", "192.168.206.2", "192.168.206.3")


def test_child_sa_without_spi_is_rejected_when_read():
    """Older output without SPIs still parses but cannot be correlated."""
    child = IPsecPolicySAOutput(SA.replace("spi-out=c82988c1 ", "")).get_installed_tunnels()[0]
    with pytest.raises(ValueError, match="lacks an outbound SPI"):
        child.get_spi_out()


def test_child_sa_invalid_spi_is_rejected():
    """A malformed SPI is rejected at parse time."""
    with pytest.raises(ValueError, match="Invalid CHILD_SA SPI"):
        IPsecPolicySAOutput(SA.replace("spi-out=c82988c1", "spi-out=zz"))


def test_states_compare_by_every_observed_field():
    """Identical reads are equal; a changed counter or another type is not."""
    first = IPsecXfrmStateOutput(TUNNEL).get_states()[0]
    assert first == IPsecXfrmStateOutput(TUNNEL).get_states()[0]
    assert first != IPsecXfrmStateOutput(TUNNEL.replace("1896(bytes)", "1897(bytes)")).get_states()[0]
    assert first != IPsecXfrmStateOutput(TUNNEL).get_states()[1]
    assert first != "esp"


def test_states_describe_themselves_in_logs_and_containers():
    """Evidence dictionaries print readable states."""
    output = IPsecXfrmStateOutput(TUNNEL)
    assert "spi=0xc82988c1" in str(output) and "spi=0xc04e51b1" in str(output)
    assert str(IPsecXfrmStateOutput("")) == "no kernel IPsec states"
    assert repr({1: output.get_states()[0]}) == "{1: " + str(output.get_states()[0]) + "}"


def test_read_states_reads_the_kernel_with_sudo_and_returns_parsed_states():
    """The kernel states are read through the sudo helper and parsed."""
    connection = NonCallableMock()
    connection.send_as_sudo_non_interactive.return_value = [line + "\n" for line in TUNNEL.splitlines()]
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        states = IPsecXfrmKeywords().read_states(connection)
    words = shlex.split(connection.send_as_sudo_non_interactive.call_args.args[0])
    assert words[:2] == ["bash", "-c"] and "ip -s xfrm state" in words[2]
    assert len(states.get_states()) == 2


def run_read_script(connection: NonCallableMock, producer: str) -> subprocess.CompletedProcess:
    """Run the script read_states sent, in a real shell, with the kernel read replaced.

    Args:
        connection (NonCallableMock): Connection double that recorded the command.
        producer (str): Shell command that stands in for the kernel read.

    Returns:
        subprocess.CompletedProcess: Exit status and output of the script.
    """
    script = shlex.split(connection.send_as_sudo_non_interactive.call_args.args[0])[2]
    return subprocess.run(["bash", "-c", script.replace("ip -s xfrm state", producer)], env={"STATES": TRANSPORT + TUNNEL, "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)


def test_read_states_removes_the_keys_on_the_host_and_keeps_every_parsed_field():
    """No key reaches the logged output, and the filtered output parses to the same states."""
    connection = NonCallableMock()
    connection.send_as_sudo_non_interactive.return_value = ""
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        IPsecXfrmKeywords().read_states(connection)
    result = run_read_script(connection, 'printf %s "$STATES"')
    assert result.returncode == 0
    assert "aead" not in result.stdout and "0x00000000000000000000" not in result.stdout
    assert IPsecXfrmStateOutput(result.stdout).get_states() == IPsecXfrmStateOutput(TRANSPORT + TUNNEL).get_states()


def test_read_states_script_fails_when_the_kernel_read_fails():
    """A failing kernel read is not hidden by the filter that follows it."""
    connection = NonCallableMock()
    connection.send_as_sudo_non_interactive.return_value = ""
    connection.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"):
        IPsecXfrmKeywords().read_states(connection)
    assert run_read_script(connection, "false").returncode != 0


def test_read_states_fails_on_a_nonzero_return_code():
    """A failed command is never parsed as an empty, valid read."""
    connection = NonCallableMock()
    connection.send_as_sudo_non_interactive.return_value = ""
    connection.get_return_code.return_value = 1
    with patch("keywords.base_keyword.get_logger"), pytest.raises(AssertionError, match="Return code was 1"):
        IPsecXfrmKeywords().read_states(connection)
