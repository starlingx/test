from typing import Dict

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.linux.log.log_grep_keywords import LogGrepKeywords

DAEMON_LOG_PATH = "/var/log/daemon.log"
# Distinctive, provider-independent fragment of the offending systemd warning.
# Matching this fragment (rather than a specific RBD volume id) catches every
# variant of the message while staying narrow enough not to flag unrelated logs.
RBD_UNIT_NAME_SPAM_PATTERN = "Failed to generate valid unit name from path"
RBD_CSI_MARKER = "rbd.csi.ceph.com"


@mark.p2
@mark.lab_has_ceph_rbd
def test_daemon_log_no_rbd_unit_name_spam() -> None:
    """Verify daemon.log is not spammed with the RBD CSI unit-name warning.

    Iterates every host in the system and verifies that
    ``/var/log/daemon.log`` contains zero occurrences of the systemd
    "Failed to generate valid unit name from path ... File name too long"
    message for Ceph RBD CSI mount points.
    """
    get_logger().log_test_case_step("Get the active controller SSH connection and the system host list")
    active_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    hosts = SystemHostListKeywords(active_controller_ssh).get_system_host_list().get_hosts()

    get_logger().log_test_case_step(f"Check {DAEMON_LOG_PATH} on each host for the RBD CSI unit-name warning")
    offending_hosts: Dict[str, int] = {}
    for host in hosts:
        host_name = host.get_host_name()
        host_ssh = LabConnectionKeywords().get_ssh_for_hostname(host_name)
        log_grep = LogGrepKeywords(host_ssh)

        count = log_grep.count_pattern_occurrences(DAEMON_LOG_PATH, RBD_UNIT_NAME_SPAM_PATTERN)
        get_logger().log_info(f"{host_name}: {count} '{RBD_UNIT_NAME_SPAM_PATTERN}' line(s) in {DAEMON_LOG_PATH}")

        if count > 0:
            # Capture a sample so the failure report shows the actual spam and
            # confirms it is the RBD CSI variant of the warning.
            sample = log_grep.grep_log_for_errors(DAEMON_LOG_PATH, RBD_UNIT_NAME_SPAM_PATTERN, secondary_pattern=RBD_CSI_MARKER, tail=3)
            get_logger().log_error(f"{host_name}: found {count} occurrence(s). Sample:\n{sample}")
            offending_hosts[host_name] = count

    get_logger().log_test_case_step("Verify no host has the RBD CSI unit-name warning in daemon.log")
    validate_equals(offending_hosts, {}, f"daemon.log must not contain the RBD CSI unit-name warning; offending hosts: {offending_hosts}")
