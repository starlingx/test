import datetime
import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.kpi.object.dor_recovery_output import DorRecoveryOutput

MTC_AGENT_LOG_PATH = "/var/log/mtcAgent.log"
DOR_RECORD_TEXT = "DOR Recovery"
# mtcAgent marks a host available in two ways:
#   add_handler            : "Info : compute-0 fdff:10:82:3::564a unlocked-enabled-available (<uuid>)"
#   mtcInvApi_update_state : "Info : controller-1 available (seq:14)"  (e.g. after an SM degrade clears)
AVAILABLE_RECORD_REGEX = "unlocked-enabled-available|mtcInvApi_update_state.* available"


class MtcAgentDorLogKeywords(BaseKeyword):
    """Keywords that read Dead Office Recovery records from /var/log/mtcAgent.log."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def get_dor_recovery(self, host_names: list[str], power_off_time: datetime.datetime) -> DorRecoveryOutput:
        """Get the DOR results of every host from mtcAgent.log, using only lines logged at or after the power-off time.

        Works for every personality. For each host the first DOR record gives the recovery time and the last
        "available" line after the power-off gives the time the host became available. Call this right after
        the hosts are confirmed available, before any lock/unlock.

        Args:
            host_names (list[str]): Names of the hosts to read results for.
            power_off_time (datetime.datetime): Power-off time on the controller clock.

        Returns:
            DorRecoveryOutput: Per-host DOR results.
        """
        dor_lines = self._grep_mtc_agent_log(DOR_RECORD_TEXT)
        available_lines = self._grep_mtc_agent_log(AVAILABLE_RECORD_REGEX, extended_regex=True)
        recovery_output = DorRecoveryOutput(dor_lines, available_lines, host_names, power_off_time)

        return recovery_output

    def _grep_mtc_agent_log(self, text: str, extended_regex: bool = False) -> list[str]:
        """Get the mtcAgent.log lines matching a fixed text or an extended regex.

        grep returns 1 when nothing matches, which is treated as an empty result. Any other failure,
        such as a missing log file, fails the command.

        Args:
            text (str): Fixed text, or extended regex when extended_regex is True.
            extended_regex (bool): Treat text as an extended regex (grep -E) instead of a fixed string.

        Returns:
            list[str]: Matching lines.
        """
        match_flag = "-E" if extended_regex else "-F"
        output = self.ssh_connection.send(f"grep -a {match_flag} {shlex.quote(text)} {MTC_AGENT_LOG_PATH} || [ $? -eq 1 ]")
        self.validate_success_return_code(self.ssh_connection)
        if isinstance(output, str):
            return output.splitlines()
        return list(output)
