from unittest.mock import patch

import paramiko

from framework.ssh.ssh_connection import SSHConnection


def test_connect_clears_cached_host_key():
    """
    A host key cached from an earlier connect does not block the next connect.
    """
    ssh_connection = SSHConnection("test", "10.0.0.1", "user", "password")
    ssh_connection.client.get_host_keys().add("10.0.0.1", "ssh-rsa", paramiko.RSAKey.generate(1024))

    with patch.object(ssh_connection.client, "connect"):
        ssh_connection.connect()

    assert "10.0.0.1" not in ssh_connection.client.get_host_keys()
