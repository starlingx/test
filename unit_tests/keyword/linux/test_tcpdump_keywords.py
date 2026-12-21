"""tcpdump capture parsing and the keywords that run a bounded capture."""

import shlex
from unittest.mock import NonCallableMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.tcpdump.object.tcpdump_output import TcpdumpOutput
from keywords.linux.tcpdump.tcpdump_keywords import TcpdumpKeywords

CAPTURE = """12:00:00.100000 IP 192.168.206.2 > 192.168.206.3: ESP(spi=0xc82988c1,seq=0x1), length 124
12:00:00.100100 IP 192.168.206.3 > 192.168.206.2: ESP(spi=0xc04e51b1,seq=0x1), length 124
12:00:00.200000 IP 192.168.206.2 > 192.168.206.3: ESP(spi=0x11111111,seq=0x5), length 100
12:00:00.300000 IP 172.16.1.5.43210 > 172.16.2.6.18081: Flags [S], seq 1, win 64240, length 0
12:00:00.300100 IP 172.16.2.6.18081 > 172.16.1.5.43210: Flags [S.], seq 2, ack 2, win 65160, length 0
12:00:00.400000 IP 172.16.1.5.5000 > 172.16.2.6.18081: UDP, length 20
12:00:00.500000 IP 192.168.206.2.4500 > 192.168.206.3.4500: UDP-encap: ESP(spi=0xaabbccdd,seq=0x2), length 100
12:00:00.600000 IP 172.16.1.5 > 172.16.2.6: ICMP echo request, id 1, seq 1, length 64
12:00:00.700000 ARP, Request who-has 192.168.206.3 tell 192.168.206.2, length 28
12:00:00.800000 IP6 fd00::2 > fd00::3: ESP(spi=0x0a0b0c0d,seq=0x1), length 100
12:00:00.900000 IP6 fd00:1::5.43210 > fd00:2::6.18080: Flags [P.], seq 1:6, ack 1, win 500, length 5
12:01:00.000000 IP 192.168.206.9 > 192.168.206.3: ESP(spi=0x22222222,seq=0x1), length 100
12:01:00.100000 IP 192.168.206.2 > 192.168.206.9: ESP(spi=0x33333333,seq=0x1), length 100
"""
PATH = "/tmp/run-1-wire"


def spis(packets: list) -> list[int]:
    """Return the SPIs of packets.

    Args:
        packets (list): Parsed packets.

    Returns:
        list[int]: SPI of each packet.
    """
    return [packet.get_spi() for packet in packets]


def test_every_ip_packet_is_parsed_and_other_lines_are_skipped():
    """The ARP line is skipped, and each IP line becomes one packet with its protocol."""
    output = TcpdumpOutput(CAPTURE)
    assert [packet.get_protocol() for packet in output.get_packets()] == ["esp", "esp", "esp", "tcp", "tcp", "udp", "udp-encap-esp", "other", "esp", "tcp", "esp", "esp"]
    assert [packet.get_family() for packet in output.get_packets()] == [4] * 8 + [6, 6, 4, 4]
    assert str(output) == "12 IP packets"


def test_esp_packets_are_selected_by_direction_and_spi():
    """Only ESP from the first host to the second host with a wanted SPI counts."""
    output = TcpdumpOutput(CAPTURE)
    assert spis(output.get_esp_packets("192.168.206.2", "192.168.206.3")) == [0xC82988C1, 0x11111111, 0xAABBCCDD]
    assert spis(output.get_esp_packets("192.168.206.2", "192.168.206.3", [0xC82988C1])) == [0xC82988C1]
    assert spis(output.get_esp_packets("192.168.206.3", "192.168.206.2")) == [0xC04E51B1]
    assert output.get_esp_packets("192.168.206.2", "192.168.206.3", [0x01020304]) == []


def test_ipv6_esp_is_selected_with_a_compressed_or_expanded_address():
    """Addresses are compared as addresses, not as text."""
    output = TcpdumpOutput(CAPTURE)
    assert spis(output.get_esp_packets("fd00:0:0:0:0:0:0:2", "fd00::3")) == [0x0A0B0C0D]


def test_flow_packets_follow_both_directions_of_one_protocol():
    """The SYN, its reply and nothing of another protocol or flow are returned."""
    output = TcpdumpOutput(CAPTURE)
    assert [str(packet) for packet in output.get_flow_packets("172.16.1.5", "172.16.2.6", "tcp", 18081)] == ["tcp 172.16.1.5.43210 > 172.16.2.6.18081", "tcp 172.16.2.6.18081 > 172.16.1.5.43210"]
    assert [str(packet) for packet in output.get_flow_packets("172.16.1.5", "172.16.2.6", "udp", 18081)] == ["udp 172.16.1.5.5000 > 172.16.2.6.18081"]
    assert output.get_flow_packets("172.16.1.5", "172.16.2.6", "tcp", 18080) == []
    assert output.get_flow_packets("172.16.1.5", "172.16.2.7", "tcp", 18081) == []


def test_ipv6_flow_packets_are_parsed():
    """IPv6 pod addresses keep their colons and still split from the port."""
    packets = TcpdumpOutput(CAPTURE).get_flow_packets("fd00:1::5", "fd00:2::6", "tcp", 18080)
    assert [str(packet) for packet in packets] == ["tcp fd00:1::5.43210 > fd00:2::6.18080"]


def test_icmp_is_not_taken_for_a_port_flow():
    """An address that ends in digits is not split into an address and a port."""
    icmp = TcpdumpOutput(CAPTURE).get_packets()[7]
    assert (icmp.get_source(), icmp.get_source_port(), icmp.get_protocol()) == ("172.16.1.5", None, "other")


def test_an_empty_capture_has_no_packets():
    """Empty output is valid and proves nothing; the caller decides what it means."""
    output = TcpdumpOutput("")
    assert output.get_packets() == []
    assert output.get_esp_packets("192.168.206.2", "192.168.206.3") == []


def test_str_describes_an_esp_packet_with_its_spi():
    """Logs show the SPI in hexadecimal."""
    assert str(TcpdumpOutput(CAPTURE).get_packets()[0]) == "esp 192.168.206.2 > 192.168.206.3 spi=0xc82988c1"


@pytest.fixture
def connection():
    """Provide a connection whose commands succeed."""
    mock = NonCallableMock()
    mock.get_return_code.return_value = 0
    with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
        yield mock


def sent_inner_command(connection: NonCallableMock, index: int = 0) -> str:
    """Return the script that a sudo call passed to sh -c.

    Args:
        connection (NonCallableMock): Connection double.
        index (int): Which sudo call to read.

    Returns:
        str: The script run by sh.
    """
    words = shlex.split(connection.send_as_sudo_non_interactive.call_args_list[index].args[0])
    assert words[:2] == ["sh", "-c"]
    return words[2]


def test_start_capture_launches_a_bounded_background_capture_and_waits_for_it(connection):
    """The capture is limited in packets and time, quoted, detached and waited for."""
    TcpdumpKeywords(connection).start_capture("enp6s19", "(esp and host 192.0.2.1) or (host 10.1.0.7)", PATH)
    inner = sent_inner_command(connection)
    assert inner == f"rm -f {PATH}.pcap {PATH}.log {PATH}.pid; nohup timeout 60 tcpdump -i enp6s19 -nn -U --immediate-mode -s 256 -Q inout -c 2000 -w {PATH}.pcap '(esp and host 192.0.2.1) or (host 10.1.0.7)' >{PATH}.log 2>&1 </dev/null & echo $! > {PATH}.pid"
    words = shlex.split(inner)
    assert words[words.index("-w") + 2] == "(esp and host 192.0.2.1) or (host 10.1.0.7)"
    assert connection.send_as_sudo_non_interactive.call_args_list[1].args[0] == f"grep -q 'listening on' {PATH}.log"


def test_start_capture_reads_packets_as_they_arrive(connection):
    """A capture stopped right after the traffic must not lose packets that libpcap still buffers."""
    TcpdumpKeywords(connection).start_capture("enp6s19", "esp", PATH)
    assert "--immediate-mode" in shlex.split(sent_inner_command(connection))


def test_start_capture_can_limit_to_one_direction(connection):
    """A caller that only cares about egress captures out, so decrypted inbound copies are excluded."""
    TcpdumpKeywords(connection).start_capture("enp6s19", "esp", PATH, direction="out")
    assert "-Q out -c 2000" in sent_inner_command(connection)


def test_start_capture_rejects_an_unknown_direction(connection):
    """Only in, out or inout reach the shell."""
    with pytest.raises(ValueError, match="direction must be"):
        TcpdumpKeywords(connection).start_capture("enp6s19", "esp", PATH, direction="sideways")
    connection.send_as_sudo_non_interactive.assert_not_called()


def test_start_capture_quotes_hostile_values(connection):
    """A filter or path with shell metacharacters stays one argument."""
    TcpdumpKeywords(connection).start_capture("eth0", "host 1.2.3.4; rm -rf /", "/tmp/a b")
    words = shlex.split(sent_inner_command(connection))
    assert "host 1.2.3.4; rm -rf /" in words
    assert "/tmp/a b.pcap" in words


def test_start_capture_removes_the_files_of_an_earlier_capture_first(connection):
    """A stale log of a reused path is removed before the new capture can write one."""
    TcpdumpKeywords(connection).start_capture("eth0", "esp", PATH)
    inner = sent_inner_command(connection)
    assert inner.index(f"rm -f {PATH}.pcap {PATH}.log {PATH}.pid;") < inner.index("tcpdump")


def test_start_capture_reports_the_log_when_tcpdump_exits_before_listening(connection):
    """A capture that dies at once fails at once, with what tcpdump or the shell printed."""
    codes = iter([0, 1, 1])  # launch ok, not listening, not running
    connection.get_return_code.side_effect = lambda: next(codes)
    connection.send_as_sudo_non_interactive.side_effect = [None, None, None, ["timeout: failed to run command 'tcpdump': No such file or directory\n"]]
    with pytest.raises(KeywordException, match="exited before listening: timeout: failed to run command 'tcpdump'"):
        TcpdumpKeywords(connection).start_capture("eth0", "esp", PATH)
    assert connection.send_as_sudo_non_interactive.call_args.args[0] == f"tail -n 20 {PATH}.log"


def test_start_capture_fails_when_the_launch_fails(connection):
    """A failed launch is reported by its return code, not by waiting for the log."""
    connection.get_return_code.return_value = 1
    with pytest.raises(AssertionError, match="Return code was 1"):
        TcpdumpKeywords(connection).start_capture("eth0", "esp", PATH)


@pytest.mark.parametrize("code,expected", [(0, True), (1, False)])
def test_listening_and_running_follow_the_command_return_code(connection, code, expected):
    """Listening is read from the tcpdump log and running from the recorded process id."""
    connection.get_return_code.return_value = code
    keywords = TcpdumpKeywords(connection)
    assert keywords.is_capture_listening(PATH) is expected
    assert keywords.is_capture_running(PATH) is expected
    assert sent_inner_command(connection, 1) == f"kill -0 $(cat {PATH}.pid)"


def test_stop_capture_interrupts_and_waits_for_the_process_to_exit(connection):
    """SIGINT lets tcpdump flush its packets, and the read only happens after the exit."""
    connection.get_return_code.return_value = 1
    TcpdumpKeywords(connection).stop_capture(PATH)
    assert sent_inner_command(connection, 0) == f"kill -INT $(cat {PATH}.pid) 2>/dev/null; true"
    assert sent_inner_command(connection, 1) == f"kill -0 $(cat {PATH}.pid)"


def test_read_capture_reads_the_file_with_sudo_and_parses_it(connection):
    """The capture is read without name resolution and parsed into packets."""
    connection.send_as_sudo_non_interactive.return_value = [line + "\n" for line in CAPTURE.splitlines()]
    output = TcpdumpKeywords(connection).read_capture(PATH)
    connection.send_as_sudo_non_interactive.assert_called_once_with(f"tcpdump -nn -r {PATH}.pcap")
    assert len(output.get_packets()) == 12


def test_read_capture_fails_on_a_nonzero_return_code(connection):
    """An unreadable capture is never parsed as an empty one."""
    connection.get_return_code.return_value = 1
    with pytest.raises(AssertionError, match="Return code was 1"):
        TcpdumpKeywords(connection).read_capture(PATH)


def test_cleanup_interrupts_and_removes_every_capture_file(connection):
    """Cleanup works whether or not the capture ever started."""
    TcpdumpKeywords(connection).cleanup_capture(PATH)
    assert sent_inner_command(connection) == f"test -f {PATH}.pid && kill -INT $(cat {PATH}.pid) 2>/dev/null; rm -f {PATH}.pcap {PATH}.log {PATH}.pid; true"


def test_capture_summary_keeps_only_the_packet_counts():
    """The listening banner and other log lines are dropped; the three counts are kept in order."""
    connection = NonCallableMock()
    connection.get_return_code.return_value = 0
    connection.send_as_sudo_non_interactive.return_value = ["listening on vlan42, link-type EN10MB (Ethernet), snapshot length 256 bytes\n", "12 packets captured\n", "15 packets received by filter\n", "0 packets dropped by kernel\n"]
    with patch("keywords.base_keyword.get_logger"):
        summary = TcpdumpKeywords(connection).read_capture_summary(PATH)
    assert summary == "12 packets captured; 15 packets received by filter; 0 packets dropped by kernel"
    assert connection.send_as_sudo_non_interactive.call_args.args[0] == f"tail -n 5 {shlex.quote(PATH + '.log')}"
