"""Kernel IPsec states parsed from ``ip -s xfrm state``."""

import re

from keywords.cloud_platform.security.objects.ipsec_xfrm_state import IPsecXfrmState
from keywords.python.string import String

# A state starts at an unindented "src ... dst ..." line; fields that a newer iproute2 may print after
# the destination do not stop the state from being read.
STATE_START = re.compile(r"^src (\S+) dst (\S+)(?:\s.*)?$")
STATE_IDENTITY = re.compile(r"^\s+proto (\S+) spi 0x([0-9a-fA-F]+)(?:\(\d+\))? reqid (\d+)(?:\(0x[0-9a-fA-F]+\))? mode (\S+)")
STATE_DIRECTION = re.compile(r"^\s+dir (\S+)")
STATE_SELECTOR = re.compile(r"^\s+sel src (\S+) dst (\S+)")
STATE_USAGE = re.compile(r"^\s+(\d+)\(bytes\), (\d+)\(packets\)")


class IPsecXfrmStateOutput:
    """Parse kernel IPsec states without accepting incomplete evidence."""

    def __init__(self, output: str | list[str]):
        """Parse every state block in the command output.

        Text before the first state, such as a privilege prompt, is ignored.
        An output without states is valid but never proves any traffic.

        Args:
            output (str | list[str]): Checked ``ip -s xfrm state`` output.

        Raises:
            ValueError: If a state lacks its identity or counters.
        """
        self.states = []
        block = None
        for line in String.normalize_command_output(output).splitlines():
            start = STATE_START.match(line)
            if start:
                self._finish(block)
                block = {"source": start[1], "destination": start[2], "usage_pending": False}
            elif block is not None:
                self._read_line(block, line)
        self._finish(block)

    @staticmethod
    def _read_line(block: dict, line: str) -> None:
        """Record one detail line of the current state.

        Args:
            block (dict): Fields collected for the current state.
            line (str): One output line after the state header.
        """
        if block["usage_pending"]:
            usage = STATE_USAGE.match(line)
            if usage:
                block["byte_count"], block["packet_count"] = int(usage[1]), int(usage[2])
                block["usage_pending"] = False
            return
        identity = STATE_IDENTITY.match(line)
        if identity:
            block.update(protocol=identity[1], spi=int(identity[2], 16), reqid=int(identity[3]), mode=identity[4])
        direction = STATE_DIRECTION.match(line)
        if direction:
            block["direction"] = direction[1]
        selector = STATE_SELECTOR.match(line)
        if selector:
            block.update(selector_source=selector[1], selector_destination=selector[2])
        if line.strip() == "lifetime current:":
            block["usage_pending"] = True

    def _finish(self, block: dict | None) -> None:
        """Validate and store the state collected so far.

        Args:
            block (dict | None): Fields collected for one state, if any.

        Raises:
            ValueError: If the state is incomplete.
        """
        if block is None:
            return
        required = ("protocol", "spi", "reqid", "mode", "byte_count", "packet_count")
        missing = [field for field in required if field not in block]
        if missing:
            raise ValueError(f"Incomplete XFRM state {block['source']}->{block['destination']}: missing {', '.join(missing)}")
        self.states.append(IPsecXfrmState(block["source"], block["destination"], block["protocol"], block["spi"], block["reqid"], block["mode"], block.get("selector_source"), block.get("selector_destination"), block["byte_count"], block["packet_count"], block.get("direction")))

    def get_states(self) -> list[IPsecXfrmState]:
        """Return every parsed state.

        Returns:
            list[IPsecXfrmState]: Parsed kernel states; empty is never proof of traffic.
        """
        return list(self.states)

    def has_spi(self, spi: int) -> bool:
        """Check whether any state carries an SPI.

        Args:
            spi (int): Security parameter index.

        Returns:
            bool: Whether the SPI is present.
        """
        return any(state.get_spi() == spi for state in self.states)

    def get_state_by_spi(self, spi: int) -> IPsecXfrmState:
        """Return the single state carrying an SPI.

        Args:
            spi (int): Security parameter index.

        Returns:
            IPsecXfrmState: The matching state.

        Raises:
            ValueError: If no state or more than one state carries the SPI.
        """
        matches = [state for state in self.states if state.get_spi() == spi]
        if len(matches) != 1:
            raise ValueError(f"Expected one XFRM state with SPI 0x{spi:08x}, found {len(matches)}")
        return matches[0]

    def __str__(self) -> str:
        """Describe the parsed states for logs.

        Returns:
            str: One line per kernel state, or a note when there are none.
        """
        return "\n".join(str(state) for state in self.states) or "no kernel IPsec states"
