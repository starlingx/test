import shlex

from framework.exceptions.validation_failure_error import ValidationFailureError
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import oidc_auth_wrap, source_openrc
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_show_keywords import DcManagerSubcloudShowKeywords
from keywords.cloud_platform.postgresql.postgresql_keywords import PostgresqlKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords

# Where a prestage for install stores its data on the subcloud, per release.
PRESTAGE_BASE_PATH = "/opt/platform-backup"
# Container image bundle written by a prestage for install.
PRESTAGE_IMAGES_BUNDLE_NAME = "local_registry_filesystem.tgz"


class DcmanagerSubcloudPrestage(BaseKeyword):
    """
    This class executes subcloud prestage command
    """

    def __init__(self, ssh_connection: SSHConnection, use_oidc: bool = False) -> None:
        """
        Constructor.

        Args:
            ssh_connection (SSHConnection): The SSH connection object used for executing commands.
            use_oidc (bool): If True, use OIDC authentication instead of source_openrc.
        """
        self.ssh_connection = ssh_connection
        self.use_oidc = use_oidc

    def _wrap_command(self, cmd: str) -> str:
        """Wrap a dcmanager command with the appropriate auth method.

        Args:
            cmd (str): Raw dcmanager command.

        Returns:
            str: Command wrapped with either source_openrc or OIDC auth.
        """
        if self.use_oidc:
            return oidc_auth_wrap(cmd)
        return source_openrc(cmd)

    def dcmanager_subcloud_prestage(self, subcloud_name: str, syspass: str, release: str = None, for_sw_deploy: bool = False, for_install: bool = False, force: bool = False, wait_completion: bool = True) -> bool:
        """
        Runs dcmanager subcloud prestage command.

        Args:
            subcloud_name (str): The name of the subcloud to check.
            syspass (str): The sysadmin password to be passed to the command.
            release (str): Release to use for prestage.
            for_sw_deploy (bool): whether to enable --for-sw-deploy flag.
            for_install (bool): enables --for_install flag.
            force (bool): whether to enable --force flag (bypasses alarm checks).
            wait_completion (bool): whether to wait for prestage to complete
        Returns:
            bool: If prestage succeeded.

        """
        cmd_options = self._build_cmd_options(release=release, for_sw_deploy=for_sw_deploy, for_install=for_install, force=force)
        command = self._wrap_command(f"dcmanager subcloud prestage {cmd_options} {subcloud_name}" f" --sysadmin-password {syspass}")

        self.ssh_connection.send(command)
        self.validate_success_return_code(self.ssh_connection)

        try:
            # Wait for the subcloud to acheive 'prestaging-packages' status
            self.wait_for_prestage(prestaging_packages=True, subcloud=subcloud_name, check_interval=2, timeout=10)

            if wait_completion:
                # Wait for the subcloud to complete prestage operation
                self.wait_for_prestage(subcloud=subcloud_name)

            return True
        except ValidationFailureError:
            return False

    def wait_for_prestage(
        self,
        subcloud: str,
        prestaging_packages: bool = False,
        expected_end_state: str = "complete",
        check_interval: int = 10,
        timeout: int = 900,
    ) -> None:
        """
        Waits for the prestage verification to be completed.

        Args:
            subcloud (str): Subcloud name.
            prestaging_packages (bool): Sets the value to check if should wait for prestaging status or complete status.
            expected_end_state (str): The expected terminal state to wait for ("complete" or "failed").
            check_interval (int): Interval to wait before looping again.
            timeout (int): Sets the await timeout.
        """

        def check_prestage() -> bool:
            """
            Checks if the prestage has been completed.

            Returns:
                bool: If prestage status is correct.
            """
            prestaged = DcManagerSubcloudShowKeywords(self.ssh_connection).get_dcmanager_subcloud_show(subcloud).get_dcmanager_subcloud_show_object().get_prestage_status()
            if prestaging_packages:
                return prestaged == "prestaging"
            else:
                if expected_end_state == "failed":
                    if prestaged == "complete":
                        return "prestage completed unexpectedly"
                    return prestaged == "failed"
                else:
                    if prestaged == "failed":
                        return "prestage failed"
                    return prestaged == "complete"

        failure_values = ["prestage completed unexpectedly"] if expected_end_state == "failed" else ["prestage failed"]
        validate_equals_with_retry(function_to_execute=check_prestage, expected_value=True, validation_description=f"Waiting for {subcloud} prestage to reach '{expected_end_state}'.", timeout=timeout, polling_sleep_time=check_interval, failure_values=failure_values)

    def dcmanager_subcloud_prestage_with_error(self, subcloud_name: str, syspass: str, release: str = None, for_sw_deploy: bool = False, force: bool = False) -> str:
        """Runs dcmanager subcloud prestage command expecting an error.

        Executes the prestage command and validates that a non-zero return code
        was received, confirming the command was rejected.

        Args:
            subcloud_name (str): The name of the subcloud.
            syspass (str): The sysadmin password.
            release (str): Release to use for prestage.
            for_sw_deploy (bool): Whether to enable --for-sw-deploy flag.
            force (bool): Whether to enable --force flag.

        Returns:
            str: Raw command output containing the error message.
        """
        cmd_options = self._build_cmd_options(release=release, for_sw_deploy=for_sw_deploy, force=force)
        command = self._wrap_command(f"dcmanager subcloud prestage {cmd_options} {subcloud_name}" f" --sysadmin-password {syspass}")

        output = self.ssh_connection.send(command)
        self.validate_cmd_rejection_return_code(self.ssh_connection)

        if isinstance(output, list):
            return "\n".join(line.strip() for line in output)
        return output.strip() if isinstance(output, str) else str(output)

    def clear_prestaged_install_data(self, subcloud_name: str, release: str) -> None:
        """Remove the data a prestage for install of the running release left on a subcloud.

        Deletes the container image bundle the prestage writes under
        /opt/platform-backup/<release>/ and clears the prestage status and versions
        dcmanager keeps for the subcloud. The ostree repository under the same
        directory is left in place: for the running release it comes from the
        subcloud install, not from the prestage.

        Args:
            subcloud_name (str): Name of the subcloud.
            release (str): Release that was prestaged, for example '26.10'.
        """
        images_bundle = f"{PRESTAGE_BASE_PATH}/{release}/{PRESTAGE_IMAGES_BUNDLE_NAME}"
        get_logger().log_info(f"Remove the prestaged image bundle {images_bundle} from {subcloud_name}")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        subcloud_ssh.send_as_sudo(f"rm -f {shlex.quote(images_bundle)}")
        self.validate_success_return_code(subcloud_ssh)

        get_logger().log_info(f"Clear the prestage status and versions of {subcloud_name}")
        PostgresqlKeywords(self.ssh_connection).query_database("dcmanager", f"update subclouds set prestage_versions=null, prestage_status=null where name='{subcloud_name}'")

    @staticmethod
    def _build_cmd_options(release: str = None, for_sw_deploy: bool = False, for_install: bool = False, force: bool = False) -> str:
        """Build command options string for prestage command.

        Args:
            release (str): Release to use for prestage.
            for_sw_deploy (bool): Whether to enable --for-sw-deploy flag.
            for_install (bool): enables --for_install flag.
            force (bool): Whether to enable --force flag.

        Returns:
            str: Command options string.
        """
        if for_install and for_sw_deploy:
            raise Exception("--for-sw-deploy and --for-install cannot be combined.")

        cmd_options = f"--release {release}" if release else ""
        cmd_options += " --for-sw-deploy" if for_sw_deploy else ""
        cmd_options += " --for-install" if for_install else ""
        cmd_options += " --force" if force else ""
        return cmd_options
