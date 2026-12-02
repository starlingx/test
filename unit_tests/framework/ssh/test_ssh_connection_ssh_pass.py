"""Command wrapping of SSH connections that reach a host through sshpass."""

import stat
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from framework.ssh.ssh_connection import SSHConnection

# sshpass stand-in that prints its last argument, which is the command the target host would receive.
FAKE_SSHPASS = '#!/bin/sh\nfor last; do :; done\nprintf %s "$last"\n'


@pytest.mark.parametrize("command", ["hostname", "ip -6 route get fd00::1", "sh -c 'echo $! > /dev/null' 2>/dev/null", "grep -q 'listening on' /tmp/a.log", 'echo "a b" | cat', "printf 'x y'; true", "it's"])
def test_ssh_pass_command_reaches_the_host_unchanged(command: str, tmp_path: Path) -> None:
    """The controller's shell must hand the exact command to ssh, single quotes included."""
    fake_sshpass = tmp_path / "sshpass"
    fake_sshpass.write_text(FAKE_SSHPASS)
    fake_sshpass.chmod(fake_sshpass.stat().st_mode | stat.S_IEXEC)
    connection = SSHConnection("compute-0", "192.0.2.1", "user", "secret")
    connection.is_connected = True
    with patch.object(connection, "_send", return_value=[]) as send:
        connection.setup_ssh_pass("compute-0", "user", "secret")
        connection.send(command)
    wrapped = send.call_args.args[0]
    received = subprocess.run(["bash", "-c", wrapped], env={"PATH": f"{tmp_path}:/usr/bin:/bin"}, capture_output=True, text=True, check=True)
    assert received.stdout == command
