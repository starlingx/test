import re
from typing import List, Optional


class AnsiblePlaybookRecapOutput:
    """Parses the PLAY RECAP section of an 'ansible-playbook' run.

    Sample recap:
        PLAY RECAP *********************************************************
        subcloud1                  : ok=120  changed=45  unreachable=0    failed=0    skipped=60   rescued=0    ignored=0
    """

    RECAP_LINE_PATTERN = re.compile(r"^\s*(?P<host>\S+)\s*:\s*ok=(?P<ok>\d+)\s+changed=(?P<changed>\d+)\s+unreachable=(?P<unreachable>\d+)\s+failed=(?P<failed>\d+)")

    def __init__(self, cmd_output: Optional[List[str] | str]):
        """Constructor.

        Args:
            cmd_output (Optional[List[str] | str]): Output of the 'ansible-playbook' command.
        """
        if cmd_output is None:
            cmd_output = ""
        if isinstance(cmd_output, list):
            cmd_output = "\n".join(cmd_output)
        self.recap_hosts = {}

        in_recap = False
        for line in cmd_output.splitlines():
            if "PLAY RECAP" in line:
                in_recap = True
                continue
            if not in_recap:
                continue
            match = self.RECAP_LINE_PATTERN.match(line)
            if match:
                self.recap_hosts[match.group("host")] = {
                    "ok": int(match.group("ok")),
                    "changed": int(match.group("changed")),
                    "unreachable": int(match.group("unreachable")),
                    "failed": int(match.group("failed")),
                }

    def has_recap(self) -> bool:
        """Check whether a PLAY RECAP with at least one host line was found.

        Returns:
            bool: True if at least one host was found in the recap, False otherwise.
        """
        return len(self.recap_hosts) > 0

    def get_failed_count(self) -> int:
        """Get the total number of failed tasks across all hosts in the recap.

        Returns:
            int: Sum of the 'failed' counters.
        """
        return sum(host["failed"] for host in self.recap_hosts.values())

    def get_unreachable_count(self) -> int:
        """Get the total number of unreachable hosts across all hosts in the recap.

        Returns:
            int: Sum of the 'unreachable' counters.
        """
        return sum(host["unreachable"] for host in self.recap_hosts.values())

    def is_successful(self) -> bool:
        """Check whether the playbook finished without failed or unreachable hosts.

        Returns:
            bool: True if a recap exists and has no failed and no unreachable hosts, False otherwise.
        """
        return self.has_recap() and self.get_failed_count() == 0 and self.get_unreachable_count() == 0
