import os
import shlex
import shutil
import subprocess
import threading
import time

import paramiko

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_not_none
from framework.web.webdriver_core import WebDriverCore
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.security.keycloak.objects.keycloak_kubectl_result_object import KubectlResultObject
from keywords.cloud_platform.security.remote_cli.object.remote_cli_tarball_info_output import RemoteCliTarballInfoOutput
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.files.yaml_keywords import YamlKeywords
from keywords.k8s.clusterrolebinding.kubectl_create_clusterrolebinding_keywords import KubectlCreateClusterRoleBindingKeywords
from keywords.k8s.files.kubectl_file_apply_keywords import KubectlFileApplyKeywords
from keywords.k8s.k8s_command_wrapper import export_k8s_config
from keywords.k8s.serviceaccount.kubectl_delete_serviceaccount_keywords import KubectlDeleteServiceAccountKeywords
from keywords.k8s.token.kubectl_create_token_keywords import KubectlCreateTokenKeywords
from web_pages.keycloak.login.keycloak_login_page import KeycloakLoginPage


class RemoteCliKeywords(BaseKeyword):
    """Keywords for setting up, using, and tearing down the remote CLI container environment.

    The remote CLI runs kubectl commands inside a Docker container on the test
    machine. Setup mirrors the CGCS __install_remote_cli flow:
      1. Download the wrs-remote-clients tarball from the build server to the test machine.
      2. Extract the tarball locally.
      3. On the controller: create a ServiceAccount + ClusterRoleBinding and
         generate a temp-kubeconfig with a short-lived token.
      4. Download temp-kubeconfig from the controller to the test machine via SFTP.
      5. Run configure_client.sh to pull the container image and configure the working directory.
    Teardown deletes the ServiceAccount and ClusterRoleBinding from the cluster.
    """

    SERVICE_ACCOUNT_NAME = "admin-user"
    SERVICE_ACCOUNT_NAMESPACE = "kube-system"
    TEMP_KUBECONFIG_NAME = "temp-kubeconfig"
    ADMIN_LOGIN_YAML = "admin-login.yaml"
    CA_CERT_NAME = "root-ca-secret.crt"
    # File in install_dir that records where the extracted tarball came from.
    TARBALL_SOURCE_MARKER = ".remote_cli_tarball_source"

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): Active controller SSH connection.
        """
        self.ssh_connection = ssh_connection
        self.file_keywords = FileKeywords(ssh_connection)
        self.yaml_keywords = YamlKeywords(ssh_connection)
        self.kubectl_file_apply = KubectlFileApplyKeywords(ssh_connection)
        self.kubectl_token = KubectlCreateTokenKeywords(ssh_connection)
        self.kubectl_crb = KubectlCreateClusterRoleBindingKeywords(ssh_connection)
        self.kubectl_delete_sa = KubectlDeleteServiceAccountKeywords(ssh_connection)
        # Set by setup() once the ServiceAccount and ClusterRoleBinding may exist, so teardown()
        # only deletes them when setup got that far.
        self.admin_login_applied = False

    def setup(self, oam_ip: str, build_server_user: str, build_server_password: str, install_dir: str, working_dir: str, docker_image: str, tarball_remote_path: str = "", build_server_ip: str = "") -> None:
        """Set up the remote CLI container on the test machine.

        If tarball_remote_path or build_server_ip are not provided, they are
        auto-discovered by reading /etc/build.info from the controller.
        Downloads the wrs-remote-clients tarball from the build server using rsync,
        extracts it locally, creates a ServiceAccount and ClusterRoleBinding on the
        controller, generates a temp-kubeconfig with a token, downloads it to the
        test machine via SFTP, then runs configure_client.sh to pull the container
        image and configure the working directory.

        Args:
            oam_ip (str): OAM floating IP of the controller. An IPv6 address is accepted with or without brackets.
            build_server_user (str): Username for the build server.
            build_server_password (str): Password for the build server.
            install_dir (str): Local directory to extract the tarball into.
            working_dir (str): Local working directory path for the remote CLI container.
            docker_image (str): Docker image reference for the remote CLI container.
            tarball_remote_path (str): Path to the tarball on the build server. Auto-discovered if empty.
            build_server_ip (str): IP or hostname of the build server. Auto-discovered if empty.
        """
        validate_not_none(working_dir, "remote_cli working_dir must be configured in security config")

        if not tarball_remote_path or not build_server_ip:
            get_logger().log_info("Auto-discovering build server and tarball path from controller /etc/build.info")
            tarball_info = self.resolve_tarball_path().get_remote_cli_tarball_info_object()
            build_server_ip = build_server_ip or tarball_info.get_build_host()
            tarball_remote_path = tarball_remote_path or tarball_info.get_tarball_path()

        validate_equals(bool(build_server_ip), True, "build_server_ip could not be resolved from /etc/build.info")
        validate_equals(bool(tarball_remote_path), True, "tarball_remote_path could not be resolved from /etc/build.info")

        configure_client_script = os.path.join(install_dir, "configure_client.sh")
        tarball_source = f"{build_server_ip}:{tarball_remote_path}"
        marker_file = os.path.join(install_dir, self.TARBALL_SOURCE_MARKER)
        if os.path.isfile(configure_client_script) and self._read_tarball_source(marker_file) == tarball_source:
            get_logger().log_info("Step 1: Tarball already extracted from the same source, skipping download")
        else:
            if os.path.isfile(configure_client_script):
                get_logger().log_info(f"Step 1: install_dir '{install_dir}' holds a client from a different or unknown source, downloading again")
            get_logger().log_info("Step 1: Download wrs-remote-clients tarball from build server")
            subprocess.run(["mkdir", "-p", install_dir], capture_output=True, text=True)
            local_tarball = self.download_file_from_build_server(
                host=build_server_ip,
                username=build_server_user,
                password=build_server_password,
                remote_glob_path=tarball_remote_path,
                local_dir=install_dir,
            )
            validate_equals(os.path.isfile(local_tarball), True, f"Tarball should be downloaded to '{local_tarball}'")

            get_logger().log_info("Step 2: Extract wrs-remote-clients tarball")
            result = subprocess.run(
                ["tar", "-xzf", local_tarball, "-C", install_dir, "--strip-components", "1"],
                capture_output=True,
                text=True,
            )
            validate_equals(result.returncode, 0, f"Tarball extraction should succeed: {result.stderr}")
            os.remove(local_tarball)
            with open(marker_file, "w") as f:
                f.write(tarball_source)

        validate_equals(os.path.isfile(configure_client_script), True, f"configure_client.sh should exist at '{configure_client_script}'")

        get_logger().log_info("Step 3: Resolve docker image from docker_image_version.sh")
        if not docker_image:
            registry_prefix = ConfigurationManager.get_security_config().get_remote_cli_docker_registry_prefix()
            docker_image = self.resolve_docker_image(install_dir, registry_prefix)
        else:
            # No need to edit docker_image_version.sh: configure_client.sh -p (step 8) writes this
            # image into remote_client_platform.sh after it sources docker_image_version.sh.
            get_logger().log_info(f"Using configured docker image: {docker_image}")

        get_logger().log_info("Step 4: Create ServiceAccount and ClusterRoleBinding on controller")
        template = get_stx_resource_path("resources/cloud_platform/security/remote_cli/admin-login.yaml")
        replacement_dict = {
            "service_account_name": self.SERVICE_ACCOUNT_NAME,
            "service_account_namespace": self.SERVICE_ACCOUNT_NAMESPACE,
        }
        self.yaml_keywords.generate_yaml_file_from_template(template, replacement_dict, self.ADMIN_LOGIN_YAML, "/tmp", copy_to_remote=True)
        # Set before applying: a failed apply can still leave the ServiceAccount created.
        self.admin_login_applied = True
        self.kubectl_file_apply.apply_resource_from_yaml(f"/tmp/{self.ADMIN_LOGIN_YAML}")

        get_logger().log_info("Step 5: Generate temp-kubeconfig with token")
        token = self.kubectl_token.create_token(self.SERVICE_ACCOUNT_NAMESPACE, self.SERVICE_ACCOUNT_NAME)
        self.ssh_connection.send(f"kubectl config --kubeconfig {self.TEMP_KUBECONFIG_NAME} set-cluster wrcp-cluster --server=https://{self._format_host_for_url(oam_ip)}:6443 --insecure-skip-tls-verify")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send(f"kubectl config --kubeconfig {self.TEMP_KUBECONFIG_NAME} set-credentials {self.SERVICE_ACCOUNT_NAME} --token={token}")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send(f"kubectl config --kubeconfig {self.TEMP_KUBECONFIG_NAME} set-context {self.SERVICE_ACCOUNT_NAME}@wrcp-cluster --cluster=wrcp-cluster --user={self.SERVICE_ACCOUNT_NAME} --namespace=default")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send(f"kubectl config --kubeconfig {self.TEMP_KUBECONFIG_NAME} use-context {self.SERVICE_ACCOUNT_NAME}@wrcp-cluster")
        self.validate_success_return_code(self.ssh_connection)
        self.ssh_connection.send(f"chmod a+rw {self.TEMP_KUBECONFIG_NAME}")
        self.validate_success_return_code(self.ssh_connection)

        get_logger().log_info("Step 6: Download temp-kubeconfig from controller to test machine via SFTP")
        if os.path.isfile(working_dir):
            os.remove(working_dir)
        result = subprocess.run(["mkdir", "-p", working_dir], capture_output=True, text=True)
        validate_equals(result.returncode, 0, f"Working directory '{working_dir}' should be created successfully: {result.stderr}")
        local_kubeconfig = os.path.join(working_dir, self.TEMP_KUBECONFIG_NAME)
        self.file_keywords.download_file(self.TEMP_KUBECONFIG_NAME, local_kubeconfig)
        validate_equals(os.path.isfile(local_kubeconfig), True, f"temp-kubeconfig should be downloaded to '{local_kubeconfig}'")

        get_logger().log_info("Step 7: Extract system-local-ca certificate from controller")
        self.ssh_connection.send(export_k8s_config(f"kubectl get secret system-local-ca -n cert-manager -o jsonpath='{{.data.ca\\.crt}}' | base64 -d > {self.CA_CERT_NAME}"))
        self.validate_success_return_code(self.ssh_connection)

        get_logger().log_info("Step 8: Run configure_client.sh on test machine")
        # Always regenerate it: it holds the address, password and region of this lab, so one
        # left in install_dir by an earlier run could belong to another lab.
        openrc_file = os.path.join(install_dir, "admin-openrc.sh")
        with open(openrc_file, "w") as f:
            f.write(self._build_admin_openrc(oam_ip))
        os.chmod(configure_client_script, 0o755)
        cfg_result = subprocess.run(
            [configure_client_script, "-k", local_kubeconfig, "-w", working_dir, "-p", docker_image],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=install_dir,
        )
        validate_equals(cfg_result.returncode, 0, f"configure_client.sh should succeed: {cfg_result.stdout} {cfg_result.stderr}")

        get_logger().log_info("Step 9: Copy CA cert to working_dir and append OS_CACERT to admin-openrc.sh")
        ca_cert_dest = os.path.join(working_dir, self.CA_CERT_NAME)
        self.file_keywords.download_file(self.CA_CERT_NAME, ca_cert_dest)
        validate_equals(os.path.isfile(ca_cert_dest), True, f"CA cert should be downloaded to '{ca_cert_dest}'")
        with open(openrc_file) as f:
            existing = f.read()
        if "OS_CACERT" not in existing:
            with open(openrc_file, "a") as f:
                f.write(f"\nexport OS_CACERT={self.CA_CERT_NAME}\n")

        get_logger().log_info("Step 10: Create .helm and .cache directories in working_dir")
        subprocess.run(["mkdir", "-p", os.path.join(working_dir, ".helm"), os.path.join(working_dir, ".cache")], capture_output=True, text=True)

        get_logger().log_info("Step 11: Pre-pull docker image to avoid timeout during kubectl execution")
        pull_result = subprocess.run(["docker", "pull", docker_image], capture_output=True, text=True, timeout=300)
        validate_equals(pull_result.returncode, 0, f"Docker image pull should succeed: {pull_result.stderr}")
        get_logger().log_info("Remote CLI setup complete")

    @staticmethod
    def _format_host_for_url(host: str) -> str:
        """Format a host address for use in a URL.

        An IPv6 address needs brackets in a URL (https://[addr]:port). The address is accepted
        with or without brackets, so callers do not have to agree on one form.

        Args:
            host (str): IPv4 address, IPv6 address (with or without brackets) or host name.

        Returns:
            str: The host, bracket-wrapped if it is an IPv6 address.
        """
        bare_host = host.strip().strip("[]")
        return f"[{bare_host}]" if ":" in bare_host else bare_host

    @staticmethod
    def _read_tarball_source(marker_file: str) -> str:
        """Read where the tarball extracted in install_dir came from.

        Args:
            marker_file (str): Path of the marker file written by setup().

        Returns:
            str: The recorded source, or an empty string if there is no marker file.
        """
        if not os.path.isfile(marker_file):
            return ""
        with open(marker_file) as f:
            return f.read().strip()

    def _build_admin_openrc(self, oam_ip: str) -> str:
        """Build the admin-openrc.sh content for the remote CLI container.

        The remote CLI runs outside the cluster, so it can only reach the public
        Keystone endpoint on the OAM network; the admin and internal endpoints are
        on the management network. The protocol follows the system's https_enabled
        setting, and the region comes from 'system show', which is the region the
        platform openrc uses.

        Args:
            oam_ip (str): OAM floating IP of the controller. An IPv6 address is accepted with or without brackets.

        Returns:
            str: Content to write to admin-openrc.sh.
        """
        system_show = SystemShowKeywords(self.ssh_connection).system_show().get_system_show_object()
        protocol = "https" if str(system_show.get_https_enabled()).lower() == "true" else "http"
        openrc_lines = [
            f"export OS_AUTH_URL={protocol}://{self._format_host_for_url(oam_ip)}:5000/v3",
            "export OS_PROJECT_NAME=admin",
            "export OS_USER_DOMAIN_NAME=Default",
            "export OS_PROJECT_DOMAIN_NAME=Default",
            "export OS_USERNAME=admin",
            f"export OS_PASSWORD={self.ssh_connection.password}",
            "export OS_INTERFACE=public",
            "export OS_IDENTITY_API_VERSION=3",
        ]
        region_name = system_show.get_region_name()
        if region_name:
            openrc_lines.append(f"export OS_REGION_NAME={region_name}")
        return "\n".join(openrc_lines) + "\n"

    def run_kubectl_in_container_with_browser_login(self, install_dir: str, working_dir: str, kubectl_cmd: str, container_kubeconfig_path: str, username: str, password: str, totp_secret: str = None, url_timeout: int = 60, completion_timeout: int = 60) -> KubectlResultObject:
        """Run kubectl inside the remote CLI container and authenticate via Keycloak browser login.

        Sources remote_client_platform.sh from install_dir to activate the container
        environment, sets KUBECONFIG to the container-internal kubeconfig path, then
        runs the kubectl command. kubelogin prints the browser URL to stdout because
        --skip-open-browser is set in the kubeconfig. Selenium navigates to the URL
        and completes the Keycloak MFA flow.

        Args:
            install_dir (str): Local directory where remote_client_platform.sh was generated by configure_client.sh.
            working_dir (str): Local working directory mounted as /wd in the remote CLI container.
            kubectl_cmd (str): kubectl command to run inside the container (without --kubeconfig).
            container_kubeconfig_path (str): Container-internal path to the OIDC kubeconfig (e.g. /wd/...).
            username (str): Keycloak username.
            password (str): Keycloak password.
            totp_secret (str): Base32 TOTP secret. Pass None for CONFIGURE_TOTP flow.
            url_timeout (int): Maximum seconds to wait for kubelogin to print the browser URL.
            completion_timeout (int): Maximum seconds to wait for kubectl to complete after login.

        Returns:
            KubectlResultObject: Result containing kubectl output.
        """
        output_lines = []
        login_url_found = [None]
        deadline = time.time() + url_timeout

        env = os.environ.copy()
        env["OSC_WORKDIR"] = working_dir
        env["CONFIG_TYPE"] = "platform"
        env["K8S_CONFIG_FILE"] = os.path.join(working_dir, self.TEMP_KUBECONFIG_NAME)
        env["FORCE_NO_SHELL"] = "true"
        platform_image_result = subprocess.run(
            ["bash", "-c", f"source {install_dir}/docker_image_version.sh && echo $PLATFORM_DOCKER_IMAGE"],
            capture_output=True,
            text=True,
        )
        env["PLATFORM_DOCKER_IMAGE"] = platform_image_result.stdout.strip()

        get_logger().log_info("Ensuring port 8000 is free for kubelogin")

        proc = subprocess.Popen(
            ["bash", install_dir + "/client_wrapper.sh"] + kubectl_cmd.split(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            cwd=install_dir,
        )

        def drain_stdout() -> None:
            for line in proc.stdout:
                output_lines.append(line)
                if login_url_found[0] is None and "visit the following URL in your browser" in line:
                    parts = line.split("http", 1)
                    if len(parts) > 1:
                        login_url_found[0] = "http" + parts[1].strip()

        drain_thread = threading.Thread(target=drain_stdout, daemon=True)
        drain_thread.start()

        while login_url_found[0] is None and time.time() < deadline:
            time.sleep(0.5)

        if login_url_found[0] is None:
            get_logger().log_error("kubelogin browser URL not found in container output within deadline; aborting login")
            proc.kill()
            drain_thread.join(timeout=10)
            result = KubectlResultObject()
            result.set_output("".join(output_lines))
            return result

        get_logger().log_info(f"kubelogin browser URL from container: {login_url_found[0]}")
        driver = WebDriverCore()
        keycloak_login_page = KeycloakLoginPage(driver)
        keycloak_login_page.navigate_to_login_url(login_url_found[0])
        keycloak_login_page.login(username=username, password=password, totp_secret=totp_secret)
        driver.quit()

        drain_thread.join(timeout=completion_timeout)
        proc.wait()

        result = KubectlResultObject()
        result.set_output("".join(output_lines))
        return result

    def prepare_oidc_kubeconfig_for_container(self, local_kubeconfig_path: str, working_dir: str, install_dir: str = "", local_ca_cert_path: str = "") -> str:
        """Copy the OIDC kubeconfig and CA cert into working_dir for container use.

        The remote CLI container mounts working_dir as /wd. The kubeconfig uses
        bare filenames (e.g. system-local-ca.crt) which resolve correctly inside
        the container since kubectl runs with /wd as the working directory.

        Args:
            local_kubeconfig_path (str): Local path to the OIDC kubeconfig on the test machine.
            working_dir (str): Local working directory mounted as /wd inside the container.
            install_dir (str): Unused, kept for API compatibility.
            local_ca_cert_path (str): Local path to the system-local-ca certificate file.

        Returns:
            str: Container-internal path to the kubeconfig (/wd/<filename>).
        """
        kubeconfig_filename = os.path.basename(local_kubeconfig_path)
        shutil.copy2(local_kubeconfig_path, os.path.join(working_dir, kubeconfig_filename))

        if local_ca_cert_path and os.path.exists(local_ca_cert_path):
            ca_cert_filename = os.path.basename(local_ca_cert_path)
            shutil.copy2(local_ca_cert_path, os.path.join(working_dir, ca_cert_filename))
            get_logger().log_info(f"CA cert copied to container working dir: {os.path.join(working_dir, ca_cert_filename)}")

        container_kubeconfig_path = f"/wd/{kubeconfig_filename}"
        get_logger().log_info(f"OIDC kubeconfig prepared for container at {container_kubeconfig_path}")
        return container_kubeconfig_path

    def resolve_docker_image(self, install_dir: str, registry_prefix: str = "") -> str:
        """Read docker_image_version.sh from the extracted tarball to get the platform docker image.

        Sources docker_image_version.sh and reads the PLATFORM_DOCKER_IMAGE variable.
        If a registry prefix is given, it is put in front of the image reference.

        Args:
            install_dir (str): Local directory where the tarball was extracted.
            registry_prefix (str): Optional registry prefix to put in front of the image reference.

        Returns:
            str: Full docker image reference.
        """
        docker_version_script = os.path.join(install_dir, "docker_image_version.sh")
        validate_equals(os.path.isfile(docker_version_script), True, f"docker_image_version.sh should exist at '{docker_version_script}'")
        result = subprocess.run(
            ["bash", "-c", f"source {docker_version_script} && echo $PLATFORM_DOCKER_IMAGE"],
            capture_output=True,
            text=True,
        )
        validate_equals(result.returncode, 0, "docker_image_version.sh should source successfully")
        platform_image = result.stdout.strip()
        validate_equals(bool(platform_image), True, "PLATFORM_DOCKER_IMAGE should be set in docker_image_version.sh")
        if registry_prefix:
            platform_image = f"{registry_prefix.strip().rstrip('/')}/{platform_image}"
        get_logger().log_info(f"Resolved docker image: {platform_image}")
        return platform_image

    def download_file_from_build_server(self, host: str, username: str, password: str, remote_glob_path: str, local_dir: str) -> str:
        """Download a file from the build server using paramiko SFTP.

        Connects directly to the build server from the test machine using
        paramiko, resolves the glob pattern to find the tarball, and downloads
        it to the local directory.

        Args:
            host (str): Build server hostname or IP.
            username (str): Build server username.
            password (str): Build server password.
            remote_glob_path (str): Full remote path, may include glob wildcard.
            local_dir (str): Local directory to download the file into.

        Returns:
            str: Local path to the downloaded file.
        """
        get_logger().log_info(f"Connecting to build server {host} via paramiko")
        ssh_client = paramiko.SSHClient()
        ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        ssh_client.connect(host, username=username, password=password, timeout=30, look_for_keys=False, allow_agent=False)

        remote_dir = os.path.dirname(remote_glob_path)
        pattern = os.path.basename(remote_glob_path)
        _, stdout, stderr = ssh_client.exec_command(f"ls {remote_dir}/{pattern} 2>/dev/null || find {remote_dir} -name '{pattern}' 2>/dev/null")
        matches = [line.strip() for line in stdout.readlines() if line.strip()]
        get_logger().log_info(f"ls output: {matches}, stderr: {''.join(stderr.readlines())}")
        validate_equals(len(matches) > 0, True, f"Tarball matching '{remote_glob_path}' should exist on build server {host}")
        remote_file = matches[0]

        local_file = os.path.join(local_dir, os.path.basename(remote_file))
        get_logger().log_info(f"Downloading {remote_file} to {local_file}")
        sftp = ssh_client.open_sftp()
        sftp.get(remote_file, local_file)
        sftp.close()
        ssh_client.close()
        get_logger().log_info(f"Tarball downloaded to {local_file}")
        return local_file

    def resolve_tarball_path(self) -> RemoteCliTarballInfoOutput:
        """Read /etc/build.info from the controller and construct the tarball path on the build server.

        Returns:
            RemoteCliTarballInfoOutput: Output object containing the resolved build server and tarball path.
        """
        build_info_lines = self.file_keywords.read_file("/etc/build.info")
        build_info = {}
        for line in build_info_lines:
            line = line.strip().strip('"')
            if "=" in line:
                key, _, value = line.partition("=")
                build_info[key.strip()] = value.strip().strip('"')
        build_number = build_info.get("BUILD_NUMBER", "")
        tarball_info_output = RemoteCliTarballInfoOutput(build_info)
        tarball_info_object = tarball_info_output.get_remote_cli_tarball_info_object()
        get_logger().log_info(f"Resolved build server: {tarball_info_object.get_build_host()}, tarball path: {tarball_info_object.get_tarball_path()} (fallback BUILD_NUMBER: {build_number})")
        return tarball_info_output

    def clear_container_token_cache(self, working_dir: str, docker_image: str) -> None:
        """Remove the OIDC token cache directory created inside the remote CLI container.

        The container runs as root so the cache/ directory in working_dir is
        root-owned and cannot be removed by the test machine user directly.
        This method runs a docker container to remove it with the correct permissions.

        Args:
            working_dir (str): Local working directory mounted as /wd in the container.
            docker_image (str): Docker image to use for the removal command.
        """
        get_logger().log_info(f"Clearing container OIDC token cache at {working_dir}/cache")
        subprocess.run(
            ["docker", "run", "--rm", "--volume", f"{working_dir}:/wd", "--entrypoint", "/bin/bash", docker_image, "-c", "rm -rf /wd/cache"],
            capture_output=True,
            text=True,
        )

    def run_command_in_container(self, install_dir: str, command: str, timeout: int = 300) -> list[str]:
        """Run a command inside the remote CLI container and fail if it does not succeed.

        Sources remote_client_platform.sh (which sets the openrc, docker image, working
        directory and kubeconfig) and then runs client_wrapper.sh with the command, the
        same way an operator uses the remote CLI. The working directory mounted as /wd
        comes from remote_client_platform.sh, as configured by setup().

        Works for any command the remote CLI supports, for example:
        - software list/show/deploy (USM commands)
        - system host-list/show (platform commands)
        - openstack server list (OpenStack commands)
        - kubectl get pods (Kubernetes commands)

        Use run_command_in_container_with_error() for commands that are expected to fail.

        Args:
            install_dir (str): Directory containing client_wrapper.sh, remote_client_platform.sh,
                and admin-openrc.sh (generated by configure_client.sh).
            command (str): The command to run (e.g., "software list", "system host-list"). It is
                split into arguments like a shell would, but shell operators such as pipes are not
                interpreted.
            timeout (int): Maximum seconds to wait for command completion. Defaults to 300.

        Returns:
            list[str]: Command output lines (stdout).
        """
        return_code, output_lines, stderr = self._run_in_container(install_dir, command, timeout)
        validate_equals(return_code, 0, f"Remote CLI command '{command}' should succeed. stderr: {stderr}")
        return output_lines

    def run_command_in_container_with_error(self, install_dir: str, command: str, timeout: int = 300) -> list[str]:
        """Run a command inside the remote CLI container without checking its exit code.

        For negative tests where the command is expected to fail. See
        run_command_in_container() for how the command is run.

        Args:
            install_dir (str): Directory containing client_wrapper.sh and remote_client_platform.sh.
            command (str): The command to run.
            timeout (int): Maximum seconds to wait for command completion. Defaults to 300.

        Returns:
            list[str]: Output lines, stdout followed by stderr, so the error message can be checked.
        """
        _, output_lines, stderr = self._run_in_container(install_dir, command, timeout)
        return output_lines + stderr.splitlines()

    def _run_in_container(self, install_dir: str, command: str, timeout: int) -> tuple[int, list[str], str]:
        """Run a command inside the remote CLI container.

        Args:
            install_dir (str): Directory containing client_wrapper.sh and remote_client_platform.sh.
            command (str): The command to run.
            timeout (int): Maximum seconds to wait for command completion.

        Returns:
            tuple[int, list[str], str]: Exit code, stdout lines, and stderr.

        Raises:
            KeywordException: If the command does not finish within the timeout.
        """
        get_logger().log_info(f"Running command in remote CLI container: {command}")

        # Quote every argument: the command line goes through 'bash -c', and client_wrapper.sh
        # re-quotes each argument it receives, so the arguments reach the container unchanged.
        quoted_command = " ".join(shlex.quote(arg) for arg in shlex.split(command))
        platform_script = shlex.quote(os.path.join(install_dir, "remote_client_platform.sh"))
        wrapper_script = shlex.quote(os.path.join(install_dir, "client_wrapper.sh"))
        shell_cmd = f"source {platform_script} && bash {wrapper_script} {quoted_command}"

        try:
            result = subprocess.run(
                ["bash", "-c", shell_cmd],
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=install_dir,
            )
        except subprocess.TimeoutExpired as e:
            raise KeywordException(f"Remote CLI command '{command}' did not finish within {timeout} seconds") from e

        if result.returncode != 0:
            get_logger().log_warning(f"Remote CLI command '{command}' returned exit code {result.returncode}. stdout: {result.stdout} stderr: {result.stderr}")
        return result.returncode, result.stdout.splitlines(), result.stderr

    def teardown(self, install_dir: str = "", working_dir: str = "") -> None:
        """Remove what setup() created on the controller and on the test machine.

        Deletes the ServiceAccount and ClusterRoleBinding if setup() got far enough to
        create them, removes the files setup() left on the controller (temp-kubeconfig,
        the CA certificate and /tmp/admin-login.yaml), and removes the local install and
        working directories when they are given. Meant to be registered with
        request.addfinalizer() right after creating this object.

        Every step runs even if an earlier one fails, so one failure does not leave the
        rest behind. The failures are then raised together, so a failed cleanup fails the
        caller instead of only being logged.

        Args:
            install_dir (str): Local directory where the tarball was extracted. Removed if provided.
            working_dir (str): Local working directory. Removed if provided.

        Raises:
            KeywordException: If one or more cleanup steps failed.
        """
        get_logger().log_info("Tearing down remote CLI environment")

        cleanup_steps = []
        if self.admin_login_applied:
            cleanup_steps.append(("delete ClusterRoleBinding", self.kubectl_crb.delete_clusterrolebinding, (self.SERVICE_ACCOUNT_NAME,)))
            cleanup_steps.append(("delete ServiceAccount", self.kubectl_delete_sa.delete_serviceaccount, (self.SERVICE_ACCOUNT_NAME, self.SERVICE_ACCOUNT_NAMESPACE)))
        for controller_file in (self.TEMP_KUBECONFIG_NAME, self.CA_CERT_NAME, f"/tmp/{self.ADMIN_LOGIN_YAML}"):
            cleanup_steps.append((f"remove {controller_file} from the controller", self._delete_controller_file, (controller_file,)))

        failures = []
        for description, cleanup_function, args in cleanup_steps:
            # Catching Exception is deliberate: the validate_* helpers raise plain Exception or
            # AssertionError, and SSH errors come in several types, so a narrower except would let
            # one failure skip the remaining steps. The failure is not swallowed: it is raised below.
            try:
                cleanup_function(*args)
            except Exception as e:
                get_logger().log_error(f"Remote CLI teardown: failed to {description}: {e}")
                failures.append(f"{description}: {e}")

        for local_dir in (install_dir, working_dir):
            if local_dir and os.path.isdir(local_dir):
                shutil.rmtree(local_dir, ignore_errors=True)
                get_logger().log_info(f"Removed local directory: {local_dir}")

        if failures:
            raise KeywordException(f"Remote CLI teardown failed: {'; '.join(failures)}")
        self.admin_login_applied = False
        get_logger().log_info("Remote CLI teardown complete")

    def _delete_controller_file(self, file_path: str) -> None:
        """Delete a file on the controller if it exists, and check that it is gone.

        Args:
            file_path (str): Path on the controller, absolute or relative to the home directory.
        """
        if not self.file_keywords.file_exists(file_path):
            return
        self.file_keywords.delete_file(file_path)
        validate_equals(self.file_keywords.file_exists(file_path), False, f"{file_path} should be removed from the controller")
