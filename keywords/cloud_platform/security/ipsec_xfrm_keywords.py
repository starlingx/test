"""Kernel IPsec state reads on an explicitly selected host."""

import shlex

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.security.objects.ipsec_xfrm_state_output import IPsecXfrmStateOutput

# The kernel prints the keys of every state. They are removed on the host, so they never reach the
# command output that the SSH layer logs. The parser does not use them.
KEY_LINE_FILTER = r"/^[[:space:]]*(aead|enc|auth|auth-trunc|comp) /d"


class IPsecXfrmKeywords(BaseKeyword):
    """Read kernel IPsec state independently of the IKE daemon."""

    def read_states(self, node_connection: SSHConnection) -> IPsecXfrmStateOutput:
        """Read the current kernel IPsec states without modifying them or exposing their keys.

        Args:
            node_connection (SSHConnection): Connection to the independently selected host.

        Returns:
            IPsecXfrmStateOutput: Parsed kernel states with usage counters.
        """
        # pipefail keeps a failing ip command from being hidden behind the filter's success.
        script = f"set -o pipefail; ip -s xfrm state | sed -E {shlex.quote(KEY_LINE_FILTER)}"
        output = node_connection.send_as_sudo_non_interactive(f"bash -c {shlex.quote(script)}")
        self.validate_success_return_code(node_connection)
        return IPsecXfrmStateOutput(output)
