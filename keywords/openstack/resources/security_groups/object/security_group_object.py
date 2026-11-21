"""Security group object representing a Neutron security group."""

from typing import List, Optional, Tuple

FULL_PORT_RANGE = (1, 65535)


class SecurityGroupObject:
    """Represents a single Neutron security group."""

    def __init__(self) -> None:
        """Initialize SecurityGroupObject with empty values."""
        self.id: str = ""
        self.name: str = ""
        self.rules: List[dict] = []

    def get_id(self) -> str:
        """Get security group ID.

        Returns:
            str: Security group UUID.
        """
        return self.id

    def set_id(self, value: str) -> None:
        """Set security group ID.

        Args:
            value (str): Security group UUID.
        """
        self.id = value

    def get_name(self) -> str:
        """Get security group name.

        Returns:
            str: Security group name.
        """
        return self.name

    def set_name(self, value: str) -> None:
        """Set security group name.

        Args:
            value (str): Security group name.
        """
        self.name = value

    def get_rules(self) -> List[dict]:
        """Get security group rules.

        Returns:
            List[dict]: List of rule dicts.
        """
        return self.rules

    def set_rules(self, rules: List[dict]) -> None:
        """Set security group rules.

        Args:
            rules (List[dict]): List of rule dicts.
        """
        self.rules = rules

    def has_allow_all_ingress_rule(self) -> bool:
        """Check if this security group has an allow-all ingress rule.

        An allow-all ingress rule permits every protocol and port from any
        source address (``0.0.0.0/0``). The stock ``default`` security group
        ships with an ingress rule that has ``protocol=None`` and
        ``remote_ip_prefix=0.0.0.0/0`` but also carries a ``remote_group_id``,
        which restricts it to members of the same security group — that rule is
        NOT allow-all and must be excluded here, otherwise this method falsely
        reports allow-all and the real open rule is never created (leaving the
        VMs unreachable over SSH/ping from a non-member monitor host).

        Returns:
            bool: True if an unrestricted allow-all ingress rule exists.
        """
        for rule in self.rules:
            if rule.get("direction") == "ingress" and rule.get("protocol") is None and rule.get("remote_group_id") is None and rule.get("remote_ip_prefix") in (None, "0.0.0.0/0"):
                return True
        return False

    def has_ingress_rule(self, protocol: Optional[str], port_range_min: Optional[int], port_range_max: Optional[int], ether_type: str) -> bool:
        """Check if this security group has an ingress rule open to any source.

        A rule matches when its protocol, port range and ether type are equal to
        the given values and it accepts traffic from any source: no
        ``remote_group_id`` and a ``remote_ip_prefix`` of None, ``0.0.0.0/0`` or
        ``::/0``. Rules restricted to a remote group or to a narrower CIDR do not
        match. The stock ``default`` security group ships with ingress rules that
        have ``protocol=None`` and no ports but are limited to members of the same
        group (``remote_group_id`` set); counting those would hide a missing open
        rule (see has_allow_all_ingress_rule).

        Neutron stores a rule created with the full port range (1-65535) with
        no port range (None/None), so the two forms are treated as equal.
        Neutron also stores an IPv6 rule created with protocol ``icmp`` as
        ``ipv6-icmp``, so those two names are treated as equal for IPv6.

        Args:
            protocol (Optional[str]): Protocol (e.g. 'tcp', 'udp', 'icmp'), or None for all.
            port_range_min (Optional[int]): Low port, or None for protocols without ports.
            port_range_max (Optional[int]): High port, or None for protocols without ports.
            ether_type (str): 'IPv4' or 'IPv6'.

        Returns:
            bool: True if a matching open ingress rule exists.
        """
        wanted_protocol = self._normalize_protocol(protocol, ether_type)
        wanted_ports = self._normalize_port_range(port_range_min, port_range_max)
        for rule in self.rules:
            if rule.get("direction") != "ingress" or rule.get("ethertype") != ether_type:
                continue
            if self._normalize_protocol(rule.get("protocol"), ether_type) != wanted_protocol:
                continue
            if self._normalize_port_range(rule.get("port_range_min"), rule.get("port_range_max")) != wanted_ports:
                continue
            if rule.get("remote_group_id") is None and rule.get("remote_ip_prefix") in (None, "0.0.0.0/0", "::/0"):
                return True
        return False

    def _normalize_port_range(self, port_range_min: Optional[int], port_range_max: Optional[int]) -> Tuple[Optional[int], Optional[int]]:
        """Map the full port range to Neutron's stored form of no port range.

        Args:
            port_range_min (Optional[int]): Low port, or None.
            port_range_max (Optional[int]): High port, or None.

        Returns:
            Tuple[Optional[int], Optional[int]]: (None, None) for the full
                range, otherwise the given values unchanged.
        """
        if (port_range_min, port_range_max) == FULL_PORT_RANGE:
            return (None, None)
        return (port_range_min, port_range_max)

    def _normalize_protocol(self, protocol: Optional[str], ether_type: str) -> Optional[str]:
        """Map an IPv6 ``icmp`` protocol to Neutron's stored form ``ipv6-icmp``.

        Args:
            protocol (Optional[str]): Protocol name, or None for all.
            ether_type (str): 'IPv4' or 'IPv6'.

        Returns:
            Optional[str]: ``ipv6-icmp`` for an IPv6 ``icmp`` rule, otherwise
                the given protocol unchanged.
        """
        if ether_type == "IPv6" and protocol == "icmp":
            return "ipv6-icmp"
        return protocol

    def __str__(self) -> str:
        """Human-readable summary.

        Returns:
            str: Summary string.
        """
        return f"SecurityGroupObject(id={self.id}, name={self.name}, rules={len(self.rules)})"
