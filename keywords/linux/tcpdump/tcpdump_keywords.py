"""Bounded packet captures on a host, started in the background and read afterwards."""

import re
import shlex

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from framework.validation.validation_response import ValidationResponse
from keywords.base_keyword import BaseKeyword
from keywords.linux.tcpdump.object.tcpdump_output import TcpdumpOutput

DEFAULT_MAX_PACKETS = 2000
DEFAULT_MAX_SECONDS = 60
SNAPSHOT_LENGTH = 256
START_TIMEOUT = 10
STOP_TIMEOUT = 15
POLL_INTERVAL = 1


class TcpdumpKeywords(BaseKeyword):
    """Capture packets with tcpdump into files owned by the caller.

    A capture is identified by a path prefix. Its packets, its tcpdump messages and
    its process id are kept in the prefix with the suffixes .pcap, .log and .pid.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Select the host to capture on.

        Args:
            ssh_connection (SSHConnection): Connection to the host that runs tcpdump.
        """
        self.ssh_connection = ssh_connection

    def start_capture(self, interface: str, capture_filter: str, capture_path: str, direction: str = "inout", max_packets: int = DEFAULT_MAX_PACKETS, max_seconds: int = DEFAULT_MAX_SECONDS) -> None:
        """Start a bounded capture in the background and wait until it listens.

        The capture ends by itself after max_packets packets or max_seconds seconds,
        so a capture that is never stopped cannot run forever. The capture reads
        packets as they arrive (--immediate-mode); otherwise libpcap can hold them
        in a buffer for up to a second, and a capture stopped right after the
        traffic would lose the packets it had not yet read.

        Args:
            interface (str): Interface to capture on.
            capture_filter (str): BPF filter expression.
            capture_path (str): Path prefix of the capture files on the host.
            direction (str): Which packets to capture: in, out or inout.
            max_packets (int): Packet limit.
            max_seconds (int): Duration limit in seconds.

        Files left by an earlier capture with the same path are removed first, so a
        stale log cannot make the wait return before tcpdump has attached.

        Raises:
            ValueError: If direction is not in, out or inout.
            KeywordException: If tcpdump exits before it listens, with the content of its log.
        """
        if direction not in ("in", "out", "inout"):
            raise ValueError(f"direction must be in, out or inout, not {direction!r}")
        files = " ".join(shlex.quote(capture_path + suffix) for suffix in (".pcap", ".log", ".pid"))
        command = f"rm -f {files}; nohup timeout {int(max_seconds)} tcpdump -i {shlex.quote(interface)} -nn -U --immediate-mode -s {SNAPSHOT_LENGTH} -Q {direction} -c {int(max_packets)} -w {shlex.quote(capture_path + '.pcap')} {shlex.quote(capture_filter)} >{shlex.quote(capture_path + '.log')} 2>&1 </dev/null & echo $! > {shlex.quote(capture_path + '.pid')}"
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(command)}")
        self.validate_success_return_code(self.ssh_connection)

        def observe_start() -> ValidationResponse:
            """Wait until tcpdump listens or has already exited.

            Returns:
                ValidationResponse: Whether the start is decided, and whether tcpdump listens.
            """
            listening = self.is_capture_listening(capture_path)
            return ValidationResponse(listening or not self.is_capture_running(capture_path), listening)

        if not validate_equals_with_retry(observe_start, True, f"Packet capture {capture_path} is listening", timeout=START_TIMEOUT, polling_sleep_time=POLL_INTERVAL):
            log = self.ssh_connection.send_as_sudo_non_interactive(f"tail -n 20 {shlex.quote(capture_path + '.log')}")
            raise KeywordException(f"Packet capture {capture_path} exited before listening: {' '.join(line.strip() for line in log)}")

    def is_capture_listening(self, capture_path: str) -> bool:
        """Report whether tcpdump has attached to the interface.

        Args:
            capture_path (str): Path prefix of the capture files on the host.

        Returns:
            bool: True once tcpdump has printed that it is listening.
        """
        self.ssh_connection.send_as_sudo_non_interactive(f"grep -q 'listening on' {shlex.quote(capture_path + '.log')}")
        return self.ssh_connection.get_return_code() == 0

    def is_capture_running(self, capture_path: str) -> bool:
        """Report whether the capture process is still alive.

        Args:
            capture_path (str): Path prefix of the capture files on the host.

        Returns:
            bool: True while the process recorded for the capture exists.
        """
        pid_file = shlex.quote(capture_path + ".pid")
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(f'kill -0 $(cat {pid_file})')}")
        return self.ssh_connection.get_return_code() == 0

    def stop_capture(self, capture_path: str) -> None:
        """Interrupt the capture and wait until it has flushed its packets and exited.

        Args:
            capture_path (str): Path prefix of the capture files on the host.
        """
        pid_file = shlex.quote(capture_path + ".pid")
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(f'kill -INT $(cat {pid_file}) 2>/dev/null; true')}")
        validate_equals_with_retry(lambda: self.is_capture_running(capture_path), False, f"Packet capture {capture_path} stopped", timeout=STOP_TIMEOUT, polling_sleep_time=POLL_INTERVAL)

    def read_capture(self, capture_path: str) -> TcpdumpOutput:
        """Read the packets of a stopped capture.

        Args:
            capture_path (str): Path prefix of the capture files on the host.

        Returns:
            TcpdumpOutput: Parsed packets.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"tcpdump -nn -r {shlex.quote(capture_path + '.pcap')}")
        self.validate_success_return_code(self.ssh_connection)
        return TcpdumpOutput(output)

    def read_capture_summary(self, capture_path: str) -> str:
        """Read the packet counts tcpdump printed when the capture stopped.

        Args:
            capture_path (str): Path prefix of the capture files on the host.

        Returns:
            str: The captured, received-by-filter and dropped-by-kernel counts, joined by "; ", or empty if none were printed.
        """
        output = self.ssh_connection.send_as_sudo_non_interactive(f"tail -n 5 {shlex.quote(capture_path + '.log')}")
        return "; ".join(line.strip() for line in output if re.search(r"packets? (captured|received by filter|dropped by kernel)", line))

    def cleanup_capture(self, capture_path: str) -> None:
        """Interrupt the capture if it still runs and remove its files.

        Safe to call when the capture was never started or is already removed.

        Args:
            capture_path (str): Path prefix of the capture files on the host.
        """
        pid_file = shlex.quote(capture_path + ".pid")
        files = " ".join(shlex.quote(capture_path + suffix) for suffix in (".pcap", ".log", ".pid"))
        command = f"test -f {pid_file} && kill -INT $(cat {pid_file}) 2>/dev/null; rm -f {files}; true"
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(command)}")
