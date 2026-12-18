"""Keywords to stop the platform NTP service from correcting the system clock."""

import shlex

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.systemctl.systemctl_keywords import SystemCTLKeywords
from keywords.linux.systemctl.systemctl_show_keywords import SystemCTLShowKeywords

# The platform runs NTP as the ntpsec unit. 'ntp' is only an alias, present while ntpsec is enabled:
# a host where ntpsec is disabled but running (e.g. a factory-installed subcloud) has no ntp unit.
# So every action and check uses the ntpsec unit itself.
NTPSEC_SERVICE_NAME = "ntpsec"
NTPSEC_UNIT_NAME = f"{NTPSEC_SERVICE_NAME}.service"
PUPPET_MANIFESTS_GLOB = "/etc/puppet/manifests/*"
PUPPET_NTP_SERVER_INCLUDE = "include ::platform::ntp::server"


class PlatformNtpKeywords(BaseKeyword):
    """Keywords to disable NTP on a platform host so a forwarded clock is not corrected, and to enable it again."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the keywords with an SSH connection.

        Args:
            ssh_connection (SSHConnection): SSH connection to the host.
        """
        self.ssh_connection = ssh_connection

    def disable_ntp(self) -> None:
        """Stop and disable NTP, and stop puppet from configuring the NTP server.

        Stops and disables the ntpsec service, then comments out the
        'include ::platform::ntp::server' lines in the puppet manifests so a
        puppet run does not re-enable NTP. Each action runs only if it is still
        needed, so calling this on a host that is already set up changes nothing.
        """
        systemctl_keywords = SystemCTLKeywords(self.ssh_connection)
        if self.is_ntp_running():
            systemctl_keywords.systemctl_stop(NTPSEC_SERVICE_NAME)
        else:
            get_logger().log_info("NTP is already stopped")
        if self.is_ntp_enabled():
            systemctl_keywords.systemctl_disable(NTPSEC_SERVICE_NAME)
        else:
            get_logger().log_info("NTP is already disabled at boot")

        if self.is_puppet_ntp_server_included():
            sed_script = f"s|^\\([[:space:]]*\\){PUPPET_NTP_SERVER_INCLUDE}|\\1#{PUPPET_NTP_SERVER_INCLUDE}|"
            self.ssh_connection.send_as_sudo(f"sed -i {shlex.quote(sed_script)} {PUPPET_MANIFESTS_GLOB}")
            self.validate_success_return_code(self.ssh_connection)
        else:
            get_logger().log_info("Puppet manifests already exclude the platform NTP server")

    def enable_ntp(self) -> None:
        """Undo disable_ntp: let puppet configure the NTP server, then enable and start NTP.

        Uncomments the 'include ::platform::ntp::server' lines in the puppet manifests,
        enables the ntpsec service at boot and starts it. Each action runs only if it is
        still needed, so calling this on a host whose NTP is already set up changes nothing.
        """
        if self.is_puppet_ntp_server_commented_out():
            sed_script = f"s|^\\([[:space:]]*\\)#{PUPPET_NTP_SERVER_INCLUDE}|\\1{PUPPET_NTP_SERVER_INCLUDE}|"
            self.ssh_connection.send_as_sudo(f"sed -i {shlex.quote(sed_script)} {PUPPET_MANIFESTS_GLOB}")
            self.validate_success_return_code(self.ssh_connection)
        else:
            get_logger().log_info("Puppet manifests already include the platform NTP server")

        systemctl_keywords = SystemCTLKeywords(self.ssh_connection)
        if self.is_ntp_enabled():
            get_logger().log_info("NTP is already enabled at boot")
        else:
            systemctl_keywords.systemctl_enable(NTPSEC_SERVICE_NAME)
        if self.is_ntp_running():
            get_logger().log_info("NTP is already running")
        else:
            systemctl_keywords.systemctl_start(NTPSEC_SERVICE_NAME)

    def is_puppet_ntp_server_commented_out(self) -> bool:
        """Check whether any puppet manifest has the platform NTP server class commented out.

        Returns:
            bool: True if a manifest has a commented 'include ::platform::ntp::server' line.
        """
        pattern = f"^[[:space:]]*#{PUPPET_NTP_SERVER_INCLUDE}"
        output = self.ssh_connection.send_as_sudo(f"grep -l {shlex.quote(pattern)} {PUPPET_MANIFESTS_GLOB} || true")
        lines = output if isinstance(output, list) else output.splitlines()
        manifests_dir = PUPPET_MANIFESTS_GLOB.rstrip("*")
        return any(line.strip().startswith(manifests_dir) for line in lines)

    def is_ntp_running(self) -> bool:
        """Check whether the NTP service is running.

        Returns:
            bool: True if the ntpsec unit is active.
        """
        return SystemCTLShowKeywords(self.ssh_connection).get_property(NTPSEC_UNIT_NAME, "ActiveState") == "active"

    def is_ntp_enabled(self) -> bool:
        """Check whether the NTP service is enabled to start at boot.

        Returns:
            bool: True if the ntpsec unit is enabled.
        """
        return SystemCTLShowKeywords(self.ssh_connection).get_property(NTPSEC_UNIT_NAME, "UnitFileState") == "enabled"

    def is_puppet_ntp_server_included(self) -> bool:
        """Check whether any puppet manifest still includes the platform NTP server class.

        Returns:
            bool: True if a manifest has an uncommented 'include ::platform::ntp::server' line.
        """
        pattern = f"^[[:space:]]*{PUPPET_NTP_SERVER_INCLUDE}"
        # grep -l lists the manifests that match; '|| true' keeps "no match" from failing the command.
        output = self.ssh_connection.send_as_sudo(f"grep -l {shlex.quote(pattern)} {PUPPET_MANIFESTS_GLOB} || true")
        lines = output if isinstance(output, list) else output.splitlines()
        manifests_dir = PUPPET_MANIFESTS_GLOB.rstrip("*")
        return any(line.strip().startswith(manifests_dir) for line in lines)
