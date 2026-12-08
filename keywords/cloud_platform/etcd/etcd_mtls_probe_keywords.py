"""Keywords for probing etcd mTLS enforcement with curl and openssl."""

import re
import shlex
from typing import Optional

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.etcd.objects.etcd_mtls_probe_result_object import EtcdMtlsProbeResultObject


class EtcdMtlsProbeKeywords(BaseKeyword):
    """Keywords for the negative/positive mTLS probes used by the etcd mTLS enforcement test."""

    def __init__(self, ssh_connection: SSHConnection) -> None:
        """
        Initialize EtcdMtlsProbeKeywords.

        Args:
            ssh_connection (SSHConnection): the ssh connection to the host that runs curl/openssl.
        """
        self.ssh_connection = ssh_connection

    @staticmethod
    def _as_text(output: "str | list[str] | None") -> str:
        """
        Normalizes the return value of an ssh send call to a single string.

        Args:
            output (str | list[str] | None): the value returned by an ssh send call, either a string, a list of strings, or None.

        Returns:
            str: the output rendered as a single string.
        """
        if output is None:
            return ""
        if isinstance(output, str):
            return output
        return "\n".join(output)

    def probe_health_endpoint(
        self,
        health_url: str,
        ca_cert_path: Optional[str] = None,
        client_cert_path: Optional[str] = None,
        client_key_path: Optional[str] = None,
        use_sudo: bool = False,
    ) -> EtcdMtlsProbeResultObject:
        """
        Queries the /health endpoint of an etcd client url with curl and returns the observed outcome.

        curl prints the HTTP status code, which is 000 when no HTTP response was received, and its own exit status is
        read right after it. The exit status tells apart a connection that was refused or timed out from a TLS handshake
        that the server rejected, which the HTTP status code alone cannot do.

        Args:
            health_url (str): the base '<scheme>://<address>:<port>' url; '/health' is appended automatically.
            ca_cert_path (Optional[str]): the CA certificate that is used to verify the server certificate.
            client_cert_path (Optional[str]): the client certificate to present.
            client_key_path (Optional[str]): the private key of the client certificate.
            use_sudo (bool): whether to run curl with sudo, needed when the client key is root only.

        Returns:
            EtcdMtlsProbeResultObject: the HTTP status code and the curl exit status of the probe.
        """
        curl_options = ["--connect-timeout 5"]
        if ca_cert_path:
            curl_options.append(f"--cacert {shlex.quote(ca_cert_path)}")
        if client_cert_path:
            curl_options.append(f"--cert {shlex.quote(client_cert_path)}")
        if client_key_path:
            curl_options.append(f"--key {shlex.quote(client_key_path)}")
        command = f"curl -s -o /dev/null -w '%{{http_code}}' {' '.join(curl_options)} {shlex.quote(health_url + '/health')}; echo \" curl_exit=$?\""
        if use_sudo:
            output = self._as_text(self.ssh_connection.send_as_sudo(command))
        else:
            output = self._as_text(self.ssh_connection.send(command))

        match = re.search(r"(\d{3}) curl_exit=(\d+)", output)
        if match is None:
            raise KeywordException(f"Could not read the curl result of {health_url}/health from the output: {output}")

        probe_result = EtcdMtlsProbeResultObject(match.group(1), int(match.group(2)), uses_tls=health_url.startswith("https://"))
        get_logger().log_info(f"etcd probe of {health_url}/health -> {probe_result}")

        return probe_result

    def generate_self_signed_client_cert(self, key_path: str, cert_path: str) -> None:
        """
        Generates a throwaway self signed client certificate on the host for a negative mTLS test.

        The certificate is not trusted by etcd, so presenting it is expected to be rejected. openssl is
        run without sudo because the files are written under /tmp.

        Args:
            key_path (str): the path the private key is written to.
            cert_path (str): the path the certificate is written to.
        """
        self.ssh_connection.send(f"openssl req -x509 -newkey rsa:2048 -keyout {shlex.quote(key_path)} -out {shlex.quote(cert_path)} -days 1 -nodes -subj '/CN=fake-client' 2>/dev/null")
        self.validate_success_return_code(self.ssh_connection)

    def remove_files(self, file_paths: list[str]) -> None:
        """
        Removes the given files on the host, used to clean up temporary test material.

        Args:
            file_paths (list[str]): the paths of the files to remove.
        """
        quoted_paths = " ".join(shlex.quote(file_path) for file_path in file_paths)
        self.ssh_connection.send(f"rm -f {quoted_paths}")
        self.validate_success_return_code(self.ssh_connection)
