"""Linux pgrep command keywords."""

import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword


class PgrepKeywords(BaseKeyword):
    """Keywords for pgrep process lookup."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize pgrep keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection for command execution.
        """
        super().__init__()
        self.ssh_connection = ssh_connection

    def get_process_count(self, process_name: str) -> int:
        """Get count of running processes matching the name.

        Runs: pgrep -c <process_name>
        Return code 1 means no match (count=0), which is not an error.

        Args:
            process_name (str): Process name to count.

        Returns:
            int: Number of matching processes (0 if none).
        """
        # pgrep -c returns rc=1 when no processes match (count=0).
        # This is expected behavior, not an error — do not add
        # validate_success_return_code here.
        output = self.ssh_connection.send_as_sudo(f"pgrep -c {process_name}")
        result = output.strip() if isinstance(output, str) else output[0].strip()
        if result.isdigit():
            return int(result)
        return 0

    def is_process_running(self, process_name: str) -> bool:
        """Check if a process is running.

        Args:
            process_name (str): Process name to check.

        Returns:
            bool: True if at least one matching process is running.
        """
        return self.get_process_count(process_name) > 0

    def get_pids(self, process_name: str) -> list:
        """Get PIDs of all processes matching the name.

        Args:
            process_name (str): Process name to search.

        Returns:
            list: List of PID strings. Empty list if no match.
        """
        # pgrep -c returns rc=1 when no processes match (count=0).
        # This is expected behavior, not an error — do not add
        # validate_success_return_code here.
        output = self.ssh_connection.send_as_sudo(f"pgrep {process_name} || true")
        if isinstance(output, str):
            lines = output.strip().split("\n")
        else:
            lines = output
        return [pid.strip() for pid in lines if pid.strip().isdigit()]

    @staticmethod
    def _bracket_pattern(pattern: str) -> str:
        """Rewrite a pgrep -f regex so it does not match the shell that carries it.

        A ``pgrep -f <pattern>`` issued through ``sh -c`` also matches the
        wrapping shell, because the pattern is part of that shell's own command
        line. Wrapping the first character in a bracket expression (``foo`` ->
        ``[f]oo``) keeps the regex matching the target while the literal text
        inside the wrapper's command line no longer matches it.

        Args:
            pattern (str): Regex to match against full command lines.

        Returns:
            str: The self-excluding regex.
        """
        return f"[{pattern[0]}]{pattern[1:]}"

    def get_pids_by_command_line(self, pattern: str) -> list:
        """Get PIDs of all processes whose full command line matches a regex.

        Runs: pgrep -f <pattern>. The pattern is rewritten so the shell running
        pgrep is never part of the result, which keeps repeated calls comparable.

        Args:
            pattern (str): Regex to match against full command lines.

        Returns:
            list: List of PID strings. Empty list if no match.
        """
        pgrep_command = f"pgrep -f {shlex.quote(self._bracket_pattern(pattern))} || true"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(pgrep_command)}")
        lines = output.strip().split("\n") if isinstance(output, str) else output
        return [pid.strip() for pid in lines if pid.strip().isdigit()]

    def start_background_process_tree_recorder(self, pattern: str, record_file: str, interval: float = 0.2) -> None:
        """Start a detached loop that records every PID of a process and its descendants.

        Launches a ``setsid`` loop on the target host that, every ``interval``
        seconds, appends to ``record_file`` the PID of each process whose command
        line matches ``pattern`` plus all of its descendants, found by walking
        parent/child links (``pgrep -P``). Following the process tree instead of
        the process group is deliberate: workers started by a playbook may call
        ``setsid`` and leave the original group, yet remain children of the
        playbook process. The loop runs detached so the caller can block on a
        long-running operation while the recording continues. Always pair with
        stop_background_process_tree_recorder.

        Args:
            pattern (str): Regex matched against full command lines to find the root processes.
            record_file (str): Remote path that accumulates the recorded PIDs. The loop's own PID is stored in '<record_file>.pid'.
            interval (float): Seconds between samples. Keep it well below the lifetime of the process being observed.
        """
        quoted_pattern = shlex.quote(self._bracket_pattern(pattern))
        quoted_record_file = shlex.quote(record_file)
        walk_function = 'walk() { for child in $(pgrep -P "$1"); do echo "$child"; walk "$child"; done; }'
        loop_body = f'{walk_function}; while true; do for root in $(pgrep -f {quoted_pattern}); do echo "$root"; walk "$root"; done >> {quoted_record_file}; sleep {interval}; done'
        pid_file = f"{record_file}.pid"
        # Same detachment technique as PkillKeywords.start_background_pkill_loop:
        # setsid so the loop survives the SSH exec channel closing, non-interactive
        # sudo to avoid PTY line-wrapping corrupting the command.
        inner = f"setsid sh -c {shlex.quote(loop_body)} >/dev/null 2>&1 & echo $! > {shlex.quote(pid_file)}"
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(inner)}")

    def stop_background_process_tree_recorder(self, record_file: str) -> None:
        """Stop a recorder started by start_background_process_tree_recorder and delete its files.

        Best-effort and idempotent: does nothing if the files are absent or the
        loop already exited.

        Args:
            record_file (str): Remote path passed to start_background_process_tree_recorder.
        """
        quoted_record_file = shlex.quote(record_file)
        quoted_pid_file = shlex.quote(f"{record_file}.pid")
        inner = f"test -f {quoted_pid_file} && kill -- -$(cat {quoted_pid_file}) 2>/dev/null; rm -f {quoted_record_file} {quoted_pid_file}; true"
        self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(inner)}")

    def get_recorded_pids(self, record_file: str) -> list:
        """Get the unique PIDs accumulated in a recorder file.

        Args:
            record_file (str): Remote path passed to start_background_process_tree_recorder.

        Returns:
            list: Sorted unique PID strings. Empty list if nothing was recorded.
        """
        sort_command = f"sort -un {shlex.quote(record_file)} 2>/dev/null || true"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(sort_command)}")
        lines = output.strip().split("\n") if isinstance(output, str) else output
        return [pid.strip() for pid in lines if pid.strip().isdigit()]

    def get_running_pids(self, pids: list) -> list:
        """Filter a list of PIDs down to those that are still alive.

        Zombie (defunct) processes are not counted as alive, since they hold no
        resources and are only waiting to be reaped.

        Args:
            pids (list): PID strings to check.

        Returns:
            list: PID strings that are still running. Empty list if none are.
        """
        if not pids:
            return []
        ps_command = f"ps -o pid=,stat= -p {','.join(pids)} || true"
        output = self.ssh_connection.send_as_sudo_non_interactive(f"sh -c {shlex.quote(ps_command)}")
        lines = output.strip().split("\n") if isinstance(output, str) else output
        running_pids = []
        for line in lines:
            fields = line.split()
            if len(fields) == 2 and fields[0].isdigit() and not fields[1].startswith("Z"):
                running_pids.append(fields[0])
        return running_pids
