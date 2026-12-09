"""Verify the kube-apiserver of every controller serves behind HAProxy."""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.files.curl_keywords import CurlKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.haproxy.haproxy_config_keywords import HaproxyConfigKeywords
from keywords.linux.hosts.hosts_file_keywords import HostsFileKeywords


@mark.p0
@mark.lab_is_multiplex
@mark.lab_is_aio
def test_multiplex_apiserver_backends() -> None:
    """Verify the kube-apiserver of every controller serves behind HAProxy.

    Preconditions:
        - All three controllers are unlocked, enabled and available

    Setup:
        - None

    Test Steps:
        1. Check every kube-apiserver backend lists all three controllers
        2. Check the kube-apiserver of every controller is ready
        3. Check the controller-2 puppet log has no hostname failure

    Teardown:
        - None
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh_connection = lab_connection_keywords.get_active_controller_ssh()
    hosts_file = HostsFileKeywords(ssh_connection).get_hosts_file()
    cluster_host_names = ["controller-0-cluster-host", "controller-1-cluster-host", "controller-2-cluster-host"]
    cluster_host_addresses = sorted(hosts_file.get_address_for_name(name) for name in cluster_host_names)

    get_logger().log_test_case_step("Check every kube-apiserver backend lists all three controllers")
    haproxy_config = HaproxyConfigKeywords(ssh_connection).get_haproxy_config()
    for backend_name in ["k8s-backend", "k8s-backend-client-crt", "k8s-backend-internal"]:
        validate_equals(haproxy_config.get_backend_addresses(backend_name), cluster_host_addresses, f"{backend_name} lists all controller addresses")
        ports = [server.get_port() for server in haproxy_config.get_backend_servers(backend_name)]
        validate_equals(ports, [16443, 16443, 16443], f"{backend_name} uses the kube-apiserver port")

    get_logger().log_test_case_step("Check the kube-apiserver of every controller is ready")
    curl_keywords = CurlKeywords(ssh_connection)
    for name in cluster_host_names:
        status_code = curl_keywords.get_http_status_code(f"{hosts_file.get_https_url_for_name(name, 16443)}/readyz")
        validate_equals(status_code, "200", f"kube-apiserver on {name} is ready")

    get_logger().log_test_case_step("Check the controller-2 puppet log has no hostname failure")
    controller_2_file_keywords = FileKeywords(lab_connection_keywords.get_ssh_pass("controller-2"))
    puppet_log = "/var/log/puppet/latest/puppet.log"
    validate_equals(controller_2_file_keywords.validate_file_exists_with_sudo(puppet_log), True, "The puppet log exists on controller-2")
    matches = controller_2_file_keywords.grep_file_with_sudo(puppet_log, "Hostname must be either")
    validate_equals("Hostname must be either" in matches, False, "The puppet log has no hostname failure")
