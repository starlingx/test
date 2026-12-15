"""OpenSSLKeywords keywords."""

import base64
from datetime import datetime, timezone

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.secret.kubectl_get_secret_keywords import KubectlGetSecretsKeywords
from keywords.openssl.object.cert_key_info_object import CertKeyInfoObject
from keywords.openssl.object.cert_key_info_output import CertKeyInfoOutput
from keywords.openssl.objects.certificate_info_object import CertificateInfoObject
from keywords.openssl.objects.certificate_info_output import CertificateInfoOutput


class OpenSSLKeywords(BaseKeyword):
    """Keyword library for OpenSSL operations such as certificate inspection and decoding.

    This class provides utility methods for interacting with OpenSSL in the context of
    Kubernetes TLS certificate validation.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize OpenSSLKeywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the target host.
        """
        self.ssh_connection = ssh_connection

    def get_cert_key_info_from_secret(self, secret_name: str, namespace: str) -> CertKeyInfoObject:
        """Extract key algorithm information from a Kubernetes TLS secret.

        Uses KubectlGetSecretsKeywords to extract cert data, then parses with openssl.

        Args:
            secret_name (str): Name of the Kubernetes secret.
            namespace (str): Namespace where the secret resides.

        Returns:
            CertKeyInfoObject: Object with key type, curve, and size.
        """
        secrets_kw = KubectlGetSecretsKeywords(self.ssh_connection)
        cert_pem = secrets_kw.get_secret_with_custom_output(secret_name, namespace, "go-template", "'{{index .data \"tls.crt\"}}'", base64=True)
        file_kw = FileKeywords(self.ssh_connection)
        file_kw.create_file_with_echo("/tmp/_cert_inspect.pem", cert_pem)

        output = self.ssh_connection.send("openssl x509 -in /tmp/_cert_inspect.pem -noout -text")
        self.validate_success_return_code(self.ssh_connection)
        file_kw.delete_file("/tmp/_cert_inspect.pem")

        raw = "\n".join(output) if isinstance(output, list) else output
        return CertKeyInfoOutput(raw).get_cert_key_info()

    def get_cert_key_info_from_file(self, cert_path: str) -> CertKeyInfoObject:
        """Extract key algorithm information from a certificate file on the host.

        Args:
            cert_path (str): Absolute path to the PEM certificate file.

        Returns:
            CertKeyInfoObject: Object with key type, curve, and size.
        """
        output = self.ssh_connection.send_as_sudo(f"openssl x509 -in {cert_path} -noout -text")
        self.validate_success_return_code(self.ssh_connection)
        raw = "\n".join(output) if isinstance(output, list) else output
        return CertKeyInfoOutput(raw).get_cert_key_info()

    def parse_cert_key_info(self, cert_text: str) -> CertKeyInfoObject:
        """Parse certificate text output to extract key algorithm information.

        Args:
            cert_text (str): Raw output from openssl x509 -text.

        Returns:
            CertKeyInfoObject: Object with key type, curve, and size.

        Raises:
            KeywordException: If key type cannot be determined.
        """
        result = CertKeyInfoOutput(cert_text).get_cert_key_info()
        if not result.get_type():
            raise KeywordException(f"Unable to determine key type from certificate output: {cert_text[:500]}")
        return result

    def verify_cert_chain(self, trusted_ca_path: str, untrusted_ica_path: str, cert_path: str) -> None:
        """Verify a certificate chain using openssl verify.

        Args:
            trusted_ca_path (str): Path to the trusted root CA PEM file.
            untrusted_ica_path (str): Path to the untrusted intermediate CA PEM file.
            cert_path (str): Path to the certificate to verify.

        Raises:
            KeywordException: If chain verification fails.
        """
        output = self.ssh_connection.send_as_sudo(f"openssl verify -trusted {trusted_ca_path} -untrusted {untrusted_ica_path} {cert_path}")
        self.validate_success_return_code(self.ssh_connection)
        raw = "\n".join(output) if isinstance(output, list) else output
        if "OK" not in raw:
            raise KeywordException(f"Certificate chain verification failed for {cert_path}: {raw}")

    def verify_certificate_against_ca(self, ca_cert_path: str, cert_path: str, is_sudo: bool = False) -> None:
        """Verify a certificate directly against its signing CA.

        For a two-level chain with no intermediate. Use verify_cert_chain when an
        intermediate CA is involved.

        Args:
            ca_cert_path (str): Path to the trusted CA PEM file.
            cert_path (str): Path to the certificate to verify.
            is_sudo (bool): Run openssl with sudo, required when the certificate
                is readable only by root (e.g. /etc/swanctl). Defaults to False.

        Raises:
            KeywordException: If verification fails.
        """
        command = f"openssl verify -CAfile {ca_cert_path} {cert_path}"
        output = self.ssh_connection.send_as_sudo(command) if is_sudo else self.ssh_connection.send(command)
        raw = "\n".join(output) if isinstance(output, list) else output
        if "OK" not in raw:
            raise KeywordException(f"Certificate {cert_path} does not verify against CA {ca_cert_path}: {raw}")

    def does_certificate_verify_against_ca(self, ca_cert_path: str, cert_path: str, is_sudo: bool = False) -> bool:
        """Check whether a certificate verifies against a CA without raising.

        Intended for negative tests that expect verification to fail (for
        example, a certificate signed by a different CA). Returns the boolean
        result instead of raising so the test can assert the expected outcome.

        Args:
            ca_cert_path (str): Path to the trusted CA PEM file.
            cert_path (str): Path to the certificate to verify.
            is_sudo (bool): Run openssl with sudo, required when the certificate
                is readable only by root (e.g. /etc/swanctl). Defaults to False.

        Returns:
            bool: True if the certificate verifies against the CA, False otherwise.
        """
        command = f"openssl verify -CAfile {ca_cert_path} {cert_path}"
        output = self.ssh_connection.send_as_sudo(command) if is_sudo else self.ssh_connection.send(command)
        raw = "\n".join(output) if isinstance(output, list) else output
        return "OK" in raw

    def create_certificate(self, key: str = None, crt: str = None, sys_domain_name: str = None) -> None:
        """
        Creates an SSL certificate file for the Kubernetes dashboard secret.

        Args:
            key (str): The path to the key file.
            crt (str): The path to the certificate file.
            sys_domain_name (str): The system domain name to be used in the certificate.
        """
        args = ""
        if key:
            args += f"-keyout {key} "
        if crt:
            args += f"-out {crt} "
        if sys_domain_name:
            args += f'-subj "/CN={sys_domain_name}"'
        self.ssh_connection.send(f"openssl req -x509 -nodes -days 365 -newkey rsa:2048 {args}")
        self.validate_success_return_code(self.ssh_connection)

    def create_ingress_certificate(self, key: str, crt: str, host: str) -> None:
        """
        Creates an SSL certificate file suitable for Kubernetes Ingress TLS secrets, including Subject Alternative Name.

        Args:
            key (str): The path to the key file.
            crt (str): The path to the certificate file.
            host (str): The hostname that the certificate should be valid for (will be used in SAN).
        """
        command = f"openssl req -x509 -nodes -days 365 -newkey rsa:2048 -keyout {key} -out {crt} -subj '/CN={host}' -addext 'subjectAltName = DNS:{host}'"
        self.ssh_connection.send(command)
        self.validate_success_return_code(self.ssh_connection)

    def generate_rsa_key(self, key_path: str, bits: int = 2048) -> None:
        """Generate an RSA private key.

        Args:
            key_path (str): Path to write the generated key.
            bits (int): Key size in bits. Defaults to 2048.
        """
        self.ssh_connection.send(f"openssl genrsa -out {key_path} {bits}")
        self.validate_success_return_code(self.ssh_connection)

    def create_self_signed_ca_certificate(self, key_path: str, cert_path: str, subj: str, days: int = 1024) -> None:
        """Create a self-signed CA certificate.

        The certificate includes the basic constraints and key usage extensions
        required for it to act as a signing CA (CA:TRUE, keyCertSign).

        Args:
            key_path (str): Path to the CA private key.
            cert_path (str): Path to write the CA certificate.
            subj (str): Certificate subject string.
            days (int): Certificate validity in days. Defaults to 1024.
        """
        ca_extensions = '-addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,digitalSignature,keyCertSign,cRLSign"'
        self.ssh_connection.send(f"openssl req -x509 -new -nodes -key {key_path} -days {days} " f'-out {cert_path} -outform PEM -subj "{subj}" {ca_extensions}')
        self.validate_success_return_code(self.ssh_connection)

    def create_certificate_signing_request(self, key_path: str, csr_path: str, subj: str, san: str = "") -> None:
        """Create a certificate signing request (CSR).

        Args:
            key_path (str): Path to the private key.
            csr_path (str): Path to write the CSR.
            subj (str): Certificate subject string.
            san (str): Subject Alternative Name extension value
                (e.g. "DNS:example.com"). If empty, no SAN is added.
        """
        san_opt = f' -addext "subjectAltName={san}"' if san else ""
        self.ssh_connection.send(f'openssl req -new -key {key_path} -out {csr_path} -subj "{subj}"{san_opt}')
        self.validate_success_return_code(self.ssh_connection)

    def sign_certificate(self, csr_path: str, ca_cert_path: str, ca_key_path: str, cert_path: str, days: int = 365, is_ca: bool = False) -> None:
        """Sign a certificate with a CA.

        Args:
            csr_path (str): Path to the CSR.
            ca_cert_path (str): Path to the CA certificate.
            ca_key_path (str): Path to the CA private key.
            cert_path (str): Path to write the signed certificate.
            days (int): Certificate validity in days. Defaults to 365.
            is_ca (bool): Sign the certificate as a CA (adds the basic constraints
                and key usage extensions required for a signing CA). Defaults to False.
        """
        extensions_option = ""
        if is_ca:
            ext_file = "/tmp/_openssl_ca_ext.cnf"
            ext_contents = "basicConstraints=critical,CA:TRUE\n" "keyUsage=critical,digitalSignature,keyCertSign,cRLSign\n"
            FileKeywords(self.ssh_connection).create_file_with_heredoc(ext_file, ext_contents)
            extensions_option = f" -extfile {ext_file}"
        self.ssh_connection.send(f"openssl x509 -req -in {csr_path} -CA {ca_cert_path} " f"-CAkey {ca_key_path} -CAcreateserial -out {cert_path} -days {days}{extensions_option}")
        self.validate_success_return_code(self.ssh_connection)

    def sign_certificate_with_extensions(self, paths: dict, ext_file_path: str, days: int = 365, extensions: str = "v3_ext") -> None:
        """Sign a leaf certificate with a CA, applying X.509 v3 extensions.

        Unlike sign_certificate, this applies an extensions file so the resulting
        certificate carries subjectAltName, keyUsage, extendedKeyUsage, and
        basicConstraints. This is required for certificates such as the K8s
        apiserver certificate, which must include
        'extendedKeyUsage = TLS Web Server Authentication' - signing without it
        produces a certificate that kubeadm rejects with
        'must specify at least one ExtKeyUsage'.

        Args:
            paths (dict): Required path keys - 'csr' (CSR path), 'ca_cert'
                (CA certificate path), 'ca_key' (CA private key path), and
                'cert' (output certificate path).
            ext_file_path (str): Path to an openssl extensions file containing the
                '[<extensions>]' section with subjectAltName/keyUsage/
                extendedKeyUsage/basicConstraints.
            days (int): Certificate validity in days. Defaults to 365.
            extensions (str): Name of the extensions section in ext_file_path.
                Defaults to 'v3_ext'.
        """
        csr_path = paths["csr"]
        ca_cert_path = paths["ca_cert"]
        ca_key_path = paths["ca_key"]
        cert_path = paths["cert"]
        self.ssh_connection.send(f"openssl x509 -req -in {csr_path} -CA {ca_cert_path} -CAkey {ca_key_path} " f"-CAcreateserial -out {cert_path} -days {days} -extfile {ext_file_path} -extensions {extensions}")
        self.validate_success_return_code(self.ssh_connection)

    def get_cert_info_from_file(self, cert_path: str) -> dict:
        """Read certificate dates and serial number from a PEM file on the remote host.

        Args:
            cert_path (str): Absolute path to the PEM certificate file on the remote host.

        Returns:
            dict: Dictionary with keys 'not_before' (datetime), 'not_after' (datetime), and 'serial' (str).
        """
        output = self.ssh_connection.send_as_sudo(f"openssl x509 -in {cert_path} -noout -dates -serial")
        self.validate_success_return_code(self.ssh_connection)
        raw = "\n".join(output) if isinstance(output, list) else output
        result = {}
        for line in raw.splitlines():
            if line.startswith("notBefore="):
                result["not_before"] = self._parse_openssl_date(line.split("=", 1)[1].strip())
            elif line.startswith("notAfter="):
                result["not_after"] = self._parse_openssl_date(line.split("=", 1)[1].strip())
            elif line.startswith("serial="):
                result["serial"] = line.split("=", 1)[1].strip()
        return result

    def get_certificate_info(self, cert_path: str) -> CertificateInfoObject:
        """Get subject, issuer, and serial from a certificate file in one call.

        Args:
            cert_path (str): Path to the certificate file.

        Returns:
            CertificateInfoObject: Object with get_subject(), get_issuer(), get_serial().
        """
        output = self.ssh_connection.send(f"openssl x509 -in {cert_path} -noout -subject -issuer -serial")
        self.validate_success_return_code(self.ssh_connection)
        return CertificateInfoOutput(output).get_certificate_info()

    def check_cert_expiry(self, cert_path: str, seconds: int = 2592000) -> bool:
        """Check if a certificate expires within the given time window.

        Args:
            cert_path (str): Path to the PEM certificate file.
            seconds (int): Time window in seconds (default 30 days = 2592000).

        Returns:
            bool: True if certificate is still valid beyond the window, False if expiring.
        """
        output = self.ssh_connection.send(f"openssl x509 -in {cert_path} -checkend {seconds} -noout > /dev/null 2>&1 && echo VALID || echo EXPIRING")
        raw = "\n".join(output) if isinstance(output, list) else output
        return "VALID" in raw

    def generate_self_signed_cert(self, key_path: str, cert_path: str, subj: str, days: int = 1, algorithm: str = "ECDSA", curve: str = "secp384r1", rsa_size: int = 4096) -> None:
        """Generate a self-signed certificate with specified key type.

        Args:
            key_path (str): Path to write the private key.
            cert_path (str): Path to write the certificate.
            subj (str): Certificate subject string.
            days (int): Validity in days. Defaults to 1.
            algorithm (str): Key algorithm ("ECDSA" or "RSA"). Defaults to "ECDSA".
            curve (str): ECDSA curve name. Defaults to "secp384r1".
            rsa_size (int): RSA key size. Defaults to 4096.
        """
        if algorithm == "ECDSA":
            cmd = f"openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:{curve} -keyout {key_path} -out {cert_path} -days {days} -subj '{subj}'"
        else:
            cmd = f"openssl req -x509 -nodes -newkey rsa:{rsa_size} -keyout {key_path} -out {cert_path} -days {days} -subj '{subj}'"
        self.ssh_connection.send(cmd)
        self.validate_success_return_code(self.ssh_connection)

    def generate_self_signed_ca_certificate_expiring_in(self, key_path: str, cert_path: str, subj: str, seconds: int) -> None:
        """Generate a self-signed CA certificate that became valid a day ago and expires after the given number of seconds.

        Args:
            key_path (str): Path to write the RSA private key.
            cert_path (str): Path to write the certificate.
            subj (str): Certificate subject string.
            seconds (int): Seconds from now until the certificate expires.
        """
        not_before = "$(date -u -d '-1 day' +%Y%m%d%H%M%SZ)"
        not_after = f"$(date -u -d '+{seconds} seconds' +%Y%m%d%H%M%SZ)"
        cmd = f"openssl req -x509 -nodes -newkey rsa:2048 -keyout {key_path} -out {cert_path} -subj '{subj}' -not_before {not_before} -not_after {not_after} -addext 'basicConstraints=critical,CA:TRUE'"
        self.ssh_connection.send(cmd)
        self.validate_success_return_code(self.ssh_connection)

    def is_certificate_expired(self, cert_path: str) -> bool:
        """Check whether a certificate file has expired.

        Args:
            cert_path (str): Path of the certificate.

        Returns:
            bool: True if the certificate is no longer valid now.
        """
        self.ssh_connection.send(f"openssl x509 -in {cert_path} -noout -checkend 0 > /dev/null")
        return self.ssh_connection.get_return_code() != 0

    def get_cert_text_from_file(self, cert_path: str) -> str:
        """Get full openssl x509 -text output from a certificate file.

        Args:
            cert_path (str): Path to the PEM certificate file.

        Returns:
            str: Full openssl x509 -noout -text output.
        """
        output = self.ssh_connection.send(f"openssl x509 -in {cert_path} -noout -text")
        self.validate_success_return_code(self.ssh_connection)
        return "\n".join(output) if isinstance(output, list) else output

    @staticmethod
    def _parse_openssl_date(date_str: str) -> datetime:
        """Parse OpenSSL date string to a timezone-aware datetime.

        Args:
            date_str (str): OpenSSL date format (e.g., 'Sep 29 04:34:00 2026 GMT').

        Returns:
            datetime: Parsed datetime object with UTC timezone.
        """
        return datetime.strptime(date_str, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)

    def get_cert_key_info_from_kubeconfig(self, kubeconfig_path: str) -> "CertKeyInfoObject":
        """Extract client certificate key info from a kubeconfig file.

        Reads the kubeconfig, extracts client-certificate-data, decodes it,
        and parses the certificate key type information.

        Args:
            kubeconfig_path (str): Path to the kubeconfig file.

        Returns:
            CertKeyInfoObject: Parsed key info from the embedded client certificate.
        """
        file_kw = FileKeywords(self.ssh_connection)
        conf_content = file_kw.read_file_with_sudo(kubeconfig_path)
        cert_b64_line = ""
        for line in conf_content:
            if "client-certificate-data" in line:
                cert_b64_line = line.strip().split()[-1]
                break
        cert_pem = base64.b64decode(cert_b64_line).decode("utf-8")
        file_kw.create_file_with_heredoc("/tmp/_kubeconfig_cert.pem", cert_pem)
        raw = self.get_cert_text_from_file("/tmp/_kubeconfig_cert.pem")
        file_kw.delete_file("/tmp/_kubeconfig_cert.pem")
        return self.parse_cert_key_info(raw)
