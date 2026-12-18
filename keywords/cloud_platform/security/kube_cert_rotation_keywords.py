"""Keywords for driving the kube-cert-rotation.sh K8s certificate renewal script.

Encapsulates the host-level operations used to test /usr/bin/kube-cert-rotation.sh:
running the script, reading the live apiserver certificate's Subject Alternative
Names, and restarting the kube-apiserver static pod and waiting for it to recover.
"""

import shlex

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords

ROTATION_SCRIPT = "/usr/bin/kube-cert-rotation.sh"
APISERVER_CERT = "/etc/kubernetes/pki/apiserver.crt"
K8S_CA_CERT = "/etc/kubernetes/pki/ca.crt"
K8S_CA_KEY = "/etc/kubernetes/pki/ca.key"
KUBELET_PKI_DIR = "/var/lib/kubelet/pki"
KUBELET_CLIENT_CERT_WITH_KEY = f"{KUBELET_PKI_DIR}/kubelet-client-cert_with_key.pem"
KUBELET_CLIENT_CURRENT = f"{KUBELET_PKI_DIR}/kubelet-client-current.pem"
CONTROL_PLANE_PROCESSES = ["kube-apiserver", "kube-scheduler", "kube-controller-manager"]
# On a controller whose certificates had expired, kube-cert-rotation.sh ran for more than 7 minutes while the API was down.
ROTATION_SCRIPT_TIMEOUT_SECONDS = 1800


class KubeCertRotationKeywords(BaseKeyword):
    """Keywords for the kube-cert-rotation.sh script and apiserver certificate handling."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): Active controller SSH connection.
        """
        self.ssh_connection = ssh_connection

    def copy_k8s_ca_readable(self, dest_cert: str, dest_key: str) -> None:
        """Copy the K8s Root CA cert and key to readable destination paths.

        The K8s Root CA under /etc/kubernetes/pki is root-only, so a non-sudo
        openssl signing operation cannot read it. This copies the CA cert and key
        (with sudo) to the given destinations and makes them world-readable so a
        subsequent openssl signing step can use them. The destinations contain the
        CA private key and must be deleted by the caller on teardown.

        Args:
            dest_cert (str): Destination path for the CA certificate copy.
            dest_key (str): Destination path for the CA private key copy.
        """
        file_keywords = FileKeywords(self.ssh_connection)
        file_keywords.copy_file(K8S_CA_CERT, dest_cert, sudo=True)
        file_keywords.copy_file(K8S_CA_KEY, dest_key, sudo=True)
        self.ssh_connection.send_as_sudo(f"chmod 644 {dest_cert} {dest_key}")

    def run_rotation_script(self, timeout: int = ROTATION_SCRIPT_TIMEOUT_SECONDS) -> str:
        """Run kube-cert-rotation.sh and return its combined output.

        The script can take several minutes, more than the default 60 second command
        timeout. When a command times out the SSH connection sends it again, which would
        start a second copy of the script while the first is still running, so the
        timeout covers the whole run.

        Args:
            timeout (int): Maximum time in seconds the script may run.
                Defaults to ROTATION_SCRIPT_TIMEOUT_SECONDS.

        The script runs through the non-interactive channel. On a controller that is not
        active, the shell prompt has no keystone_admin part, and the interactive channel
        then waits for the expected prompt until the thread timeout.

        Returns:
            str: The script's stdout/stderr output.

        Raises:
            AssertionError: If the script exits with a non-zero code or prints an ERROR line,
                for example when the controller is not active.
        """
        get_logger().log_info(f"Running {ROTATION_SCRIPT}")
        # stderr is merged into stdout inside the shell, because the non-interactive sudo wrapper discards the outer stderr.
        script_command = shlex.quote(f"{ROTATION_SCRIPT} --v=5 2>&1")
        output = self.ssh_connection.send_as_sudo_non_interactive(f"bash -c {script_command}", command_timeout=timeout)
        raw = "\n".join(output) if isinstance(output, list) else output
        get_logger().log_info(f"kube-cert-rotation.sh output:\n{raw}")
        error_lines = [line.strip() for line in raw.splitlines() if line.strip().startswith("ERROR:")]
        assert not error_lines, f"{ROTATION_SCRIPT} reported errors: {error_lines}"
        self.validate_success_return_code(self.ssh_connection)
        return raw

    def get_apiserver_sans(self) -> str:
        """Read the Subject Alternative Names from the live apiserver certificate.

        Returns:
            str: An openssl subjectAltName value (e.g. 'DNS:controller-0,IP:<addr>'),
                normalised to the 'DNS:...,IP:...' request format.
        """
        output = self.ssh_connection.send_as_sudo(f"cat {APISERVER_CERT} | openssl x509 -noout -ext subjectAltName")
        raw = "\n".join(output) if isinstance(output, list) else output
        san_entries = []
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("DNS:") or line.startswith("IP Address:") or line.startswith("IP:"):
                for part in line.split(","):
                    part = part.strip().replace("IP Address:", "IP:")
                    if part.startswith("DNS:") or part.startswith("IP:"):
                        san_entries.append(part)
        get_logger().log_info(f"apiserver certificate SANs: {san_entries}")
        return ",".join(san_entries)

    def restart_apiserver(self) -> None:
        """Restart the kube-apiserver and resync sysinv, then wait for recovery.

        Mirrors the CGTS-72399-validated procedure: stop the kube-apiserver static
        pod container (kubelet recreates it) and restart the sysinv conductor and
        inventory services so the platform re-reads the updated certificate, then
        wait for the Kubernetes API to become available again.
        """
        get_logger().log_info("Restarting kube-apiserver and resyncing sysinv")
        self.ssh_connection.send_as_sudo("crictl ps | awk '/kube-apiserver/{print$1}' | xargs -r crictl stop")
        self.ssh_connection.send_as_sudo("sm-restart service sysinv-conductor")
        self.ssh_connection.send_as_sudo("sm-restart service sysinv-inv")

        # Use the framework's proven API-availability wait rather than parsing the
        # /readyz string (which returns a newline-less 'ok' that is unreliable to
        # match in captured SSH output).
        KubectlGetPodsKeywords(self.ssh_connection).wait_for_kubernetes_api_available(timeout=600)

    def wait_for_api_available(self, timeout: int = 600) -> None:
        """Wait for the Kubernetes API to become available (without restarting anything).

        Used after kube-cert-rotation.sh runs: the script restarts the apiserver
        itself, so the test only needs to wait for the API to come back - it must
        NOT trigger another restart.

        Args:
            timeout (int): Maximum time to wait in seconds. Defaults to 600.
        """
        KubectlGetPodsKeywords(self.ssh_connection).wait_for_kubernetes_api_available(timeout=timeout)

    def install_kubelet_client_certificate(self, key_path: str, cert_path: str) -> None:
        """Install a kubelet client certificate and point kubelet-client-current.pem at it.

        Concatenates the key and certificate into a single PEM in the kubelet PKI
        directory, then replaces the kubelet-client-current.pem symlink so kubelet
        uses the new certificate after it restarts.

        Args:
            key_path (str): Path to the kubelet client private key.
            cert_path (str): Path to the kubelet client certificate signed by the K8s Root CA.
        """
        get_logger().log_info(f"Installing kubelet client certificate {KUBELET_CLIENT_CERT_WITH_KEY}")
        script = f"cat {shlex.quote(key_path)} {shlex.quote(cert_path)} > {KUBELET_CLIENT_CERT_WITH_KEY}"
        self.ssh_connection.send_as_sudo(f"sh -c {shlex.quote(script)}")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send_as_sudo(f"ln -sfn {KUBELET_CLIENT_CERT_WITH_KEY} {KUBELET_CLIENT_CURRENT}")
        self.validate_success_return_code(self.ssh_connection)

    def reload_control_plane_certificates(self) -> None:
        """Send SIGHUP to kube-apiserver, kube-scheduler and kube-controller-manager so they reload their certificates.

        Uses pidof, which matches the full process name. pkill matches only the first
        15 characters, so it cannot target kube-controller-manager.
        """
        for process_name in CONTROL_PLANE_PROCESSES:
            get_logger().log_info(f"Sending SIGHUP to {process_name}")
            # 'kill -HUP' rather than 'kill -s SIGHUP': the controller's sh only accepts the signal name without the SIG prefix.
            self.ssh_connection.send_as_sudo(f"sh -c 'kill -HUP $(pidof {process_name})'")
            self.validate_success_return_code(self.ssh_connection)
