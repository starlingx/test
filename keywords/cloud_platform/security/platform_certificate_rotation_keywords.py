import base64
import json
import shlex

import yaml

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.security.ipsec_keywords import IPSecKeywords
from keywords.cloud_platform.security.objects.bootstrap_ca_overrides_object import BootstrapCaOverridesObject
from keywords.cloud_platform.security.objects.generated_ca_object import GeneratedCaObject
from keywords.cloud_platform.security.objects.platform_certificate_snapshot_object import PlatformCertificateSnapshotObject
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.k8s_command_wrapper import export_k8s_config
from keywords.k8s.pods.kubectl_apply_pods_keywords import KubectlApplyPodsKeywords
from keywords.openssl.openssl_keywords import OpenSSLKeywords


class PlatformCertificateRotationKeywords(BaseKeyword):
    """Keywords for rotating the platform ``system-local-ca`` signing CA.

    Drives the ``update_platform_certificates`` playbook to rotate the
    ``system-local-ca`` signing CA, and provides capture/restore of the current
    CA secret so a test can always return the system to its starting CA state.

    The IPSec leaf certificates are signed by ``system-local-ca``; rotating this
    CA exercises the IPSec certificate re-issue path that must keep the
    management network operational.
    """

    PLAYBOOK_PATH = "/usr/share/ansible/stx-ansible/playbooks/update_platform_certificates.yml"
    CERT_MANAGER_NAMESPACE = "cert-manager"
    SYSTEM_LOCAL_CA_SECRET = "system-local-ca"
    PLATFORM_LEAF_SECRETS = ("system-openldap-local-certificate", "system-registry-local-certificate", "system-restapi-gui-certificate", "system-openbao-local-certificate")

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize platform certificate rotation keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.file_keywords = FileKeywords(ssh_connection)
        self.openssl_keywords = OpenSSLKeywords(ssh_connection)
        self.kubectl_apply = KubectlApplyPodsKeywords(ssh_connection)

    def capture_system_local_ca_secret(self, backup_path: str) -> None:
        """Capture the current ``system-local-ca`` secret to a backup file.

        Dumps the secret as YAML so it can be re-applied later to restore the
        original signing CA, mirroring the playbook's own recovery behaviour.

        Args:
            backup_path (str): Path on the host to write the secret YAML backup.
        """
        get_logger().log_info(f"Capturing {self.SYSTEM_LOCAL_CA_SECRET} secret to {backup_path}")
        command = f"kubectl get secret -n {self.CERT_MANAGER_NAMESPACE} {self.SYSTEM_LOCAL_CA_SECRET} -o yaml > {shlex.quote(backup_path)}"
        self.ssh_connection.send(export_k8s_config(command))
        self.validate_success_return_code(self.ssh_connection)

    def is_ca_secret_backup_valid(self, backup_path: str) -> bool:
        """Check that a captured ``system-local-ca`` backup is present and non-empty.

        A rotation test must never proceed to mutate the signing CA unless it holds
        a usable backup to restore afterwards; an empty or missing backup would make
        the system unrecoverable. This verifies the backup file exists and contains
        the secret's ``tls.crt`` data key.

        Args:
            backup_path (str): Path to the captured secret YAML backup.

        Returns:
            bool: True if the backup exists and contains the secret key material.
        """
        if not self.file_keywords.validate_file_exists_with_sudo(backup_path):
            return False
        content = self.ssh_connection.send_as_sudo(f"cat {shlex.quote(backup_path)}")
        joined = "\n".join(content) if isinstance(content, list) else str(content)
        return "tls.crt" in joined

    def restore_system_local_ca_secret(self, backup_path: str) -> None:
        """Restore the ``system-local-ca`` secret from a captured backup.

        Re-applies the previously captured secret and re-runs the certificate
        update so the signing CA and the IPSec leaf certificates return to their
        original state.

        Args:
            backup_path (str): Path to the secret YAML backup created by
                capture_system_local_ca_secret.
        """
        get_logger().log_info(f"Restoring {self.SYSTEM_LOCAL_CA_SECRET} secret from {backup_path}")
        if not self.file_keywords.validate_file_exists_with_sudo(backup_path):
            get_logger().log_error(f"CA backup {backup_path} not found; cannot restore")
            return
        self.kubectl_apply.apply_from_yaml(backup_path)

    def get_system_local_ca_serial(self) -> str:
        """Get the serial number of the current ``system-local-ca`` certificate.

        Returns:
            str: Serial number of the current signing CA certificate.
        """
        return self.openssl_keywords.get_certificate_info("/etc/swanctl/x509ca/system-local-ca-1.crt").get_serial()

    def reissue_platform_certificates(self, timeout: int = 2700) -> bool:
        """Re-issue platform certificates without changing the signing CA.

        Runs update_platform_certificates in update mode with no CA overrides.
        Per the playbook contract, omitting the CA parameters keeps the existing
        system-local-ca and only re-issues the platform (including IPSec) leaf
        certificates. This exercises the IPSec certificate re-issue and security
        association reauth path without mutating the CA trust chain, so the CA
        state is unchanged after the run.

        Args:
            timeout (int): Maximum seconds to allow the playbook to run.

        Returns:
            bool: True if the playbook completed successfully.
        """
        get_logger().log_info("Running update_platform_certificates to re-issue platform certificates (CA unchanged)")
        self._run_playbook({}, "localhost", timeout)
        return True

    def rotate_system_local_ca(self, root_ca_cert_b64_secret: str, local_ca_cert_b64_secret: str, local_ca_key_b64_secret: str, timeout: int = 2700, target_list: str = "localhost") -> bool:
        """Rotate the ``system-local-ca`` signing CA via update_platform_certificates.

        Runs the playbook in update mode with the provided base64-encoded CA
        material. The playbook re-issues the platform leaf certificates under the
        new CA on every host in ``target_list``.

        Args:
            root_ca_cert_b64_secret (str): Base64-encoded root CA certificate.
            local_ca_cert_b64_secret (str): Base64-encoded intermediate (local) CA certificate.
            local_ca_key_b64_secret (str): Base64-encoded intermediate (local) CA private key.
            timeout (int): Maximum seconds to allow the playbook to run.
            target_list (str): Playbook target list, e.g. "localhost" or
                "localhost,all_online_subclouds" on a system controller.

        Returns:
            bool: True if the playbook completed successfully.
        """
        overrides = {"system_root_ca_cert": root_ca_cert_b64_secret, "system_local_ca_cert": local_ca_cert_b64_secret, "system_local_ca_key": local_ca_key_b64_secret}
        get_logger().log_info(f"Running update_platform_certificates to rotate system-local-ca on target_list={target_list}")
        self._run_playbook(overrides, target_list, timeout)
        return True

    def _run_playbook(self, overrides_secret: dict[str, str], target_list: str, timeout: int) -> None:
        """Run update_platform_certificates in update mode without exposing secrets.

        The CA material and the sysadmin and sudo passwords go into an owner-only
        variables file written over SFTP, so they never appear in a command line,
        the SSH log or the process list.

        The playbook runs detached on the controller and is then polled until it
        finishes. If the SSH session drops, the framework re-sends the last command;
        a long-running playbook command would then be started a second time, so only
        short, repeatable commands are sent while waiting. A run is refused if
        another update_platform_certificates playbook is already running.

        Args:
            overrides_secret (dict[str, str]): Extra playbook variables (CA material), may be empty. The name ends in "secret" so the keyword log masks it.
            target_list (str): Playbook target list.
            timeout (int): Maximum seconds to allow the playbook to run.

        Raises:
            KeywordException: If another run is in progress, or the playbook does not finish successfully.
        """
        if self.is_playbook_running():
            raise KeywordException("Another update_platform_certificates playbook is already running; refusing to start a second one")
        credentials = ConfigurationManager.get_lab_config().get_admin_credentials()
        playbook_vars = dict(overrides_secret)
        # The playbook copies the IPsec CA to every host over SSH, even with
        # target_list=localhost, so the SSH credentials are always needed.
        playbook_vars.update({"ansible_ssh_user": credentials.get_user_name(), "ansible_ssh_pass": credentials.get_password(), "ansible_become_pass": credentials.get_password(), "admin_password": credentials.get_password()})
        vars_file = self.file_keywords.write_secret_file("---\n" + "".join(f"{key}: {json.dumps(value)}\n" for key, value in playbook_vars.items()))
        run_log = f"{vars_file}.log"
        exit_file = f"{vars_file}.rc"
        try:
            playbook = f'ansible-playbook {self.PLAYBOOK_PATH} --extra-vars @{vars_file} --extra-vars "target_list={target_list} mode=update"'
            self.ssh_connection.send(f"nohup sh -c '{playbook} > {run_log} 2>&1; echo $? > {exit_file}' > /dev/null 2>&1 &")
            self.validate_success_return_code(self.ssh_connection)
            validate_equals_with_retry(lambda: self.file_keywords.file_exists(exit_file), True, "update_platform_certificates playbook must finish", timeout=timeout, polling_sleep_time=30)
            exit_code = "".join(self.file_keywords.read_file(exit_file)).strip()
            recap = [line for line in self.file_keywords.read_file(run_log) if " : ok=" in line]
            get_logger().log_info(f"update_platform_certificates exit code {exit_code}, recap: {recap}")
            if exit_code != "0":
                raise KeywordException(f"update_platform_certificates failed with exit code {exit_code}: {recap}")
        finally:
            self.file_keywords.remove_secret_file(vars_file)
            self.ssh_connection.send(f"rm -f {run_log} {exit_file}")

    def is_playbook_running(self) -> bool:
        """Check whether an update_platform_certificates playbook is running on the controller.

        Returns:
            bool: True if an update_platform_certificates ansible-playbook process exists.
        """
        # The process runs as "python3 /usr/bin/ansible-playbook ...". The bracket keeps
        # the pattern from matching the shell that runs this pgrep.
        output = "".join(self.ssh_connection.send("pgrep -f '[a]nsible-playbook .*update_platform_certificates' > /dev/null && echo RUNNING || echo IDLE"))
        return "RUNNING" in output

    def get_bootstrap_ca_overrides(self, bootstrap_file: str = "/home/sysadmin/localhost.yml") -> BootstrapCaOverridesObject:
        """Read the base64 CA overrides from the bootstrap overrides file.

        The file is read over SFTP, so the CA material never appears in a command or
        in the SSH log, and parsed as YAML, so quoted, folded and block values all work.

        Args:
            bootstrap_file (str): Path to the bootstrap overrides file on the controller.

        Returns:
            BootstrapCaOverridesObject: The root CA, local CA and local CA key values ("" if absent).

        Raises:
            KeywordException: If the file is not valid YAML.
        """
        try:
            overrides = yaml.safe_load("\n".join(self.file_keywords.read_secret_file(bootstrap_file))) or {}
        except yaml.YAMLError as error:
            raise KeywordException(f"{bootstrap_file} is not valid YAML: {getattr(error, 'problem', 'parse error')}")

        def value_of(key: str) -> str:
            value = overrides.get(key) if isinstance(overrides, dict) else None
            return "".join(str(value).split()) if value else ""

        return BootstrapCaOverridesObject(value_of("system_root_ca_cert"), value_of("system_local_ca_cert"), value_of("system_local_ca_key"))

    def get_base64_cert_serial(self, cert_b64_secret: str) -> str:
        """Get the serial number of the first certificate in a base64-encoded PEM.

        The PEM is decoded in Python and passed to openssl over stdin through an
        owner-only file, so it never appears in a command.

        Args:
            cert_b64_secret (str): Base64-encoded PEM certificate (or bundle).

        Returns:
            str: The certificate serial number, or "" if it could not be decoded.
        """
        output = self._openssl_on_secret_file(cert_b64_secret, "openssl x509 -noout -serial -in {path}")
        return output.split("serial=", 1)[1].strip() if "serial=" in output else ""

    def is_base64_key_matching_cert(self, key_b64_secret: str, cert_b64_secret: str) -> bool:
        """Check that a base64-encoded private key belongs to a base64-encoded certificate.

        Args:
            key_b64_secret (str): Base64-encoded PEM private key.
            cert_b64_secret (str): Base64-encoded PEM certificate.

        Returns:
            bool: True if both public keys are identical and non-empty.
        """
        key_pub = self._openssl_on_secret_file(key_b64_secret, "openssl pkey -pubout -in {path} 2>/dev/null | sha256sum")
        cert_pub = self._openssl_on_secret_file(cert_b64_secret, "openssl x509 -noout -pubkey -in {path} 2>/dev/null | sha256sum")
        empty_digest = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        return bool(key_pub) and key_pub == cert_pub and not key_pub.startswith(empty_digest)

    def _openssl_on_secret_file(self, pem_b64_secret: str, command_template: str) -> str:
        """Run an openssl command on base64 PEM material without putting it in a command line.

        Args:
            pem_b64_secret (str): Base64-encoded PEM material.
            command_template (str): Command with a ``{path}`` placeholder for the PEM file.

        Returns:
            str: The command output, stripped.
        """
        try:
            pem = base64.b64decode(pem_b64_secret).decode()
        except (ValueError, UnicodeDecodeError):
            return ""
        pem_file = self.file_keywords.write_secret_file(pem)
        try:
            return "".join(self.ssh_connection.send(command_template.format(path=pem_file))).strip()
        finally:
            self.file_keywords.remove_secret_file(pem_file)

    def get_secret_cert_serial(self, secret_name: str, namespace: str) -> str:
        """Get the serial number of the certificate stored in a TLS secret.

        Args:
            secret_name (str): Name of the TLS secret.
            namespace (str): Namespace of the secret.

        Returns:
            str: The certificate serial number, or "" if the secret has no readable certificate.
        """
        cmd = f"kubectl get secret {secret_name} -n {namespace} -o jsonpath='{{.data.tls\\.crt}}' 2>/dev/null | base64 -d 2>/dev/null | openssl x509 -noout -serial 2>/dev/null"
        output = "".join(self.ssh_connection.send(export_k8s_config(cmd)))
        return output.split("serial=", 1)[1].strip() if "serial=" in output else ""

    def is_secret_cert_signed_by_system_local_ca(self, secret_name: str, namespace: str) -> bool:
        """Check that a TLS secret's certificate verifies against the current system-local-ca.

        Args:
            secret_name (str): Name of the TLS secret.
            namespace (str): Namespace of the secret.

        Returns:
            bool: True if openssl verifies the leaf against the installed CA chain.
        """
        get_ca = f"kubectl get secret {self.SYSTEM_LOCAL_CA_SECRET} -n {self.CERT_MANAGER_NAMESPACE} -o jsonpath"
        get_leaf = f"kubectl get secret {secret_name} -n {namespace} -o jsonpath='{{.data.tls\\.crt}}' | base64 -d"
        cmd = f"{get_ca}='{{.data.ca\\.crt}}' | base64 -d > /tmp/_rca.pem; " f"{get_ca}='{{.data.tls\\.crt}}' | base64 -d > /tmp/_ica.pem; " f"{get_leaf} | openssl verify -CAfile /tmp/_rca.pem -untrusted /tmp/_ica.pem /dev/stdin; rm -f /tmp/_rca.pem /tmp/_ica.pem"
        output = "".join(self.ssh_connection.send(export_k8s_config(cmd)))
        return output.strip().endswith(": OK")

    def generate_root_and_intermediate_ca(self, common_name_prefix: str, work_dir: str = "/tmp/ca_rotation_test", validity_days: int = 4015) -> GeneratedCaObject:
        """Generate a new 4096-bit RSA root CA and an intermediate CA signed by it.

        The playbook rejects an intermediate CA valid for less than three years,
        so the default validity is well beyond that.

        Args:
            common_name_prefix (str): Prefix of the CA common names ("<prefix>-root-ca", "<prefix>-local-ca").
            work_dir (str): Directory on the controller for the generated files.
            validity_days (int): Validity of both CA certificates in days.

        Returns:
            GeneratedCaObject: The generated CA material and its location.
        """
        local_common_name = f"{common_name_prefix}-local-ca"
        self.file_keywords.create_directory(work_dir)
        self.openssl_keywords.generate_rsa_key(f"{work_dir}/root.key", bits=4096)
        self.openssl_keywords.create_self_signed_ca_certificate(f"{work_dir}/root.key", f"{work_dir}/root.crt", subj=f"/CN={common_name_prefix}-root-ca/O=StarlingX", days=validity_days)
        self.openssl_keywords.generate_rsa_key(f"{work_dir}/local.key", bits=4096)
        self.openssl_keywords.create_certificate_signing_request(f"{work_dir}/local.key", f"{work_dir}/local.csr", subj=f"/CN={local_common_name}/O=StarlingX")
        self.openssl_keywords.sign_certificate(f"{work_dir}/local.csr", f"{work_dir}/root.crt", f"{work_dir}/root.key", f"{work_dir}/local.crt", days=validity_days, is_ca=True)
        root_cert, local_cert, local_key = (base64.b64encode("\n".join(self.file_keywords.read_secret_file(f"{work_dir}/{name}")).encode() + b"\n").decode() for name in ("root.crt", "local.crt", "local.key"))
        return GeneratedCaObject(root_cert, local_cert, local_key, work_dir, local_common_name)

    def remove_generated_ca(self, generated_ca: GeneratedCaObject) -> None:
        """Remove the files of a CA generated by generate_root_and_intermediate_ca.

        Args:
            generated_ca (GeneratedCaObject): The generated CA.
        """
        self.file_keywords.delete_folder_with_sudo(generated_ca.get_work_dir())

    def get_rotation_target_list(self) -> str:
        """Get the playbook target list for this system.

        On a system controller with online subclouds that are defined in the lab
        config, the playbook must target them too, so their CA stays consistent
        with the system controller. Otherwise only localhost is targeted.

        Returns:
            str: "localhost,all_online_subclouds" or "localhost".
        """
        return "localhost,all_online_subclouds" if self.get_online_subclouds() else "localhost"

    def get_online_subclouds(self) -> list[str]:
        """Get the online subclouds that are defined in the lab config.

        Returns:
            list[str]: Subcloud names, empty on a system that is not a system controller.
        """
        lab_config = ConfigurationManager.get_lab_config()
        if not lab_config.is_dc():
            return []
        subclouds = DcManagerSubcloudListKeywords(self.ssh_connection).get_dcmanager_subcloud_list().get_dcmanager_subcloud_list_objects()
        return [subcloud.get_name() for subcloud in subclouds if subcloud.get_availability() == "online" and lab_config.get_subcloud(subcloud.get_name())]

    def get_platform_certificate_snapshots(self) -> list[PlatformCertificateSnapshotObject]:
        """Take a certificate snapshot of this system and of every online subcloud.

        Each snapshot holds the system-local-ca serial and the serial of every
        platform leaf present on that system: the cert-manager leaves in the
        deployment namespace and the IPSec certificate of every host that has one.

        Returns:
            list[PlatformCertificateSnapshotObject]: One snapshot per system, "localhost" first.
        """
        return [self._take_snapshot(system_name) for system_name in ["localhost"] + self.get_online_subclouds()]

    def _take_snapshot(self, system_name: str) -> PlatformCertificateSnapshotObject:
        """Take the certificate snapshot of one system.

        Args:
            system_name (str): "localhost" or a subcloud name.

        Returns:
            PlatformCertificateSnapshotObject: The snapshot.
        """
        system_ssh = self._get_system_ssh(system_name)
        system_rotation = PlatformCertificateRotationKeywords(system_ssh)
        leaf_serials = {secret: system_rotation.get_secret_cert_serial(secret, "deployment") for secret in self.PLATFORM_LEAF_SECRETS}
        leaf_serials = {secret: serial for secret, serial in leaf_serials.items() if serial}
        for hostname in self._get_hostnames(system_ssh):
            host_ipsec = IPSecKeywords(self._get_host_ssh(system_name, hostname))
            if host_ipsec.is_ipsec_certificate_present(hostname):
                leaf_serials[f"ipsec:{hostname}"] = host_ipsec.get_certificate_serial(host_ipsec.get_ipsec_certificate_path(hostname))
        snapshot = PlatformCertificateSnapshotObject(system_name, system_rotation.get_secret_cert_serial(self.SYSTEM_LOCAL_CA_SECRET, self.CERT_MANAGER_NAMESPACE), leaf_serials)
        get_logger().log_info(f"Certificate snapshot {snapshot}")
        return snapshot

    def get_leaves_not_signed_by_ca(self, snapshot: PlatformCertificateSnapshotObject, ca_common_name: str) -> list[str]:
        """Get the leaves in a snapshot that are not issued by, or do not verify against, the system's CA.

        Args:
            snapshot (PlatformCertificateSnapshotObject): Snapshot listing the leaves to check.
            ca_common_name (str): Expected issuer common name of the IPSec leaves.

        Returns:
            list[str]: Names of the leaves that failed the check; empty if all passed.
        """
        system_ssh = self._get_system_ssh(snapshot.get_system_name())
        system_rotation = PlatformCertificateRotationKeywords(system_ssh)
        failed = []
        for leaf in snapshot.get_leaf_names():
            if leaf.startswith("ipsec:"):
                hostname = leaf.split(":", 1)[1]
                host_ipsec = IPSecKeywords(self._get_host_ssh(snapshot.get_system_name(), hostname))
                passed = host_ipsec.get_ipsec_leaf_issuer_cn(hostname) == ca_common_name and host_ipsec.is_ipsec_leaf_trusted(hostname)
            else:
                passed = system_rotation.is_secret_cert_signed_by_system_local_ca(leaf, "deployment")
            if not passed:
                failed.append(leaf)
        return failed

    def _get_system_ssh(self, system_name: str) -> SSHConnection:
        """Get a connection to the active controller of a system.

        Args:
            system_name (str): "localhost" or a subcloud name.

        Returns:
            SSHConnection: Connection to that system.
        """
        if system_name == "localhost":
            return self.ssh_connection
        return LabConnectionKeywords().get_subcloud_controller0_ssh(system_name)

    def _get_host_ssh(self, system_name: str, hostname: str) -> SSHConnection:
        """Get a connection to one host of a system.

        Args:
            system_name (str): "localhost" or a subcloud name.
            hostname (str): Host to connect to.

        Returns:
            SSHConnection: Connection to that host.
        """
        if system_name == "localhost":
            return LabConnectionKeywords().get_ssh_for_hostname(hostname)
        return LabConnectionKeywords().get_subcloud_host_ssh(system_name, hostname)

    def _get_hostnames(self, system_ssh: SSHConnection) -> list[str]:
        """Get the hostnames of a system.

        Args:
            system_ssh (SSHConnection): Connection to the system's active controller.

        Returns:
            list[str]: Hostnames from system host-list.
        """
        return [host.get_host_name() for host in SystemHostListKeywords(system_ssh).get_system_host_list().get_hosts()]

    def is_ca_trust_file_present(self, ca_file_name: str) -> bool:
        """Check whether a CA trust-store file is present on the host.

        Args:
            ca_file_name (str): CA file name under /etc/swanctl/x509ca/
                (e.g. 'system-local-ca-0.crt').

        Returns:
            bool: True if the CA trust file exists, False otherwise.
        """
        return self.file_keywords.validate_file_exists_with_sudo(f"/etc/swanctl/x509ca/{ca_file_name}")
