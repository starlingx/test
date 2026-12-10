from typing import Optional, Tuple

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_deploy_show_output import DcManagerSubcloudDeployShowOutput
from keywords.server.power_keywords import PowerKeywords


class DCManagerSubcloudDeployKeywords(BaseKeyword):
    """
    This class defines the keywords for subcloud phased subcloud deployment operations.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): ssh for the active controller
        """
        self.ssh_connection = ssh_connection

    def dcmanager_subcloud_deploy_abort(self, subcloud_name: str):
        """Aborts the subcloud deployment using 'dcmanager subcloud deploy abort'.

        Args:
            subcloud_name (str): a str name for the subcloud.
        """
        # Execute the command
        cmd = f"dcmanager subcloud deploy abort {subcloud_name}"
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

    def dcmanager_subcloud_deploy_complete(self, subcloud_name: str):
        """Completes the subcloud deployment using 'dcmanager subcloud deploy complete'.

        Args:
            subcloud_name (str): a str name for the subcloud.
        """
        # Execute the command
        cmd = f"dcmanager subcloud deploy complete {subcloud_name}"
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

    def dcmanager_subcloud_deploy_create(self, subcloud_name: str, wait_for_status: bool = True, release_id: Optional[str] = None):
        """Creates the subcloud using 'dcmanager subcloud deploy create'.

        Args:
            subcloud_name (str): a str name for the subcloud.
            wait_for_status (bool): wheteher to check for status or not default is True
            release_id (Optional[str]): Optional release ID for N-1/N-2 deployments.
        """
        # Get the subcloud config
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        # Get the subcloud deployment assets
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
        bootstrap_file = sc_assets.get_bootstrap_file()
        deploy_file = sc_assets.get_deployment_config_file()
        install_file = sc_assets.get_install_file()

        # Get the subcloud bootstrap address
        boot_add = sc_config.get_first_controller().get_ip()
        # Execute the command
        cmd = f"dcmanager subcloud deploy create --bootstrap-address {boot_add} --bootstrap-values {bootstrap_file} --install-values {install_file} --bmc-password {sc_config.get_bm_password()} --deploy-config {deploy_file}"
        if release_id:
            cmd += f" --release {release_id}"
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        # validate subcloud status until complete
        if wait_for_status:
            success_status = "create-complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_install(self, subcloud_name: str, wait_for_status: bool = True, release_id: Optional[str] = None, install_file: Optional[str] = None):
        """Installs the subcloud using 'dcmanager subcloud deploy install'.

        Args:
            subcloud_name (str): a str name for the subcloud.
            wait_for_status (bool): wheteher to check for status or not default is True
            release_id (Optional[str]): Optional release ID for N-1/N-2 deployments.
            install_file (Optional[str]): Remote install-values file to use instead of the deployment asset one.
        """
        # Get the subcloud config
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)

        admin_creds = sc_config.get_admin_credentials()
        install_file = install_file or sc_assets.get_install_file()

        # For a duplex subcloud, the controllers must be powered off before install
        # reimages controller-0. Enforce this out-of-band via BMC regardless of
        # the subcloud's reported state.
        PowerKeywords(self.ssh_connection).power_off_subcloud(subcloud_name)

        # Execute the command
        cmd = f"dcmanager subcloud deploy install {subcloud_name} --sysadmin-password {admin_creds.get_password()} --bmc-password {sc_config.get_bm_password()} --install-values {install_file}"
        if release_id:
            cmd += f" --release {release_id}"
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        # validate subcloud status until complete
        if wait_for_status:
            success_status = "install-complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_bootstrap(self, subcloud_name: str, wait_for_status: bool = True):
        """Bootstraps the subcloud using 'dcmanager subcloud deploy bootstrap'.

        Args:
            subcloud_name (str): a str name for the subcloud.
            wait_for_status (bool): wheteher to check for status or not default is True
        """
        # Get the subcloud config
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)

        admin_creds = sc_config.get_admin_credentials()
        bootstrap_file = sc_assets.get_bootstrap_file()
        # Get the subcloud bootstrap address
        boot_add = sc_config.get_first_controller().get_ip()

        # Execute the command
        cmd = f"dcmanager subcloud deploy bootstrap {subcloud_name} --sysadmin-password {admin_creds.get_password()} --bootstrap-address {boot_add} --bootstrap-values {bootstrap_file} "
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        # validate subcloud status until complete
        if wait_for_status:
            success_status = "bootstrap-complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_config(self, subcloud_name: str, wait_for_status: bool = True, deploy_config_file: Optional[str] = None):
        """Configures the subcloud using 'dcmanager subcloud deploy config'.

        Args:
            subcloud_name (str): a str name for the subcloud.
            wait_for_status (bool): wheteher to check for status or not default is True
            deploy_config_file (Optional[str]): Deployment config file to apply instead of the subcloud's
                default one from the deployment assets. For the AIO-SX to AIO-DX migration this is the
                AIO-DX file, which must only contain the changes for controller-1.
        """
        # Get the subcloud config
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)

        admin_creds = sc_config.get_admin_credentials()
        deploy_file = deploy_config_file or sc_assets.get_deployment_config_file()

        # Execute the command
        cmd = f"dcmanager subcloud deploy config {subcloud_name} --sysadmin-password {admin_creds.get_password()} --deploy-config {deploy_file} "
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        # validate subcloud status until complete
        if wait_for_status:
            success_status = "complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_enroll(
        self,
        subcloud_name: str,
        factory_restored: bool = False,
        wait_for_status: bool = True,
        bootstrap_address: Optional[str] = None,
        bootstrap_values: Optional[str] = None,
        install_values: Optional[str] = None,
        bmc_password: Optional[str] = None,
    ):
        """Enrolls (or re-enrolls) a subcloud using 'dcmanager subcloud deploy enroll'.

        With no overrides, the bootstrap address is the first controller's IP, the files come
        from the deployment assets and the admin password is used for both --sysadmin-password
        and --bmc-password. Pass the optional overrides to use different values, for example to
        retry a failed enroll with the same address and BMC password that 'subcloud add --enroll'
        used.

        Args:
            subcloud_name (str): Name of the subcloud to enroll.
            factory_restored (bool): True if the subcloud was just restored to factory state, in
                which case only the sysadmin password is passed. Defaults to False.
            wait_for_status (bool): Whether to wait for the subcloud to reach 'enroll-complete'.
                Defaults to True.
            bootstrap_address (Optional[str]): Bootstrap address to use instead of the first
                controller's IP.
            bootstrap_values (Optional[str]): Bootstrap-values file to use instead of the one in
                the deployment assets.
            install_values (Optional[str]): Install-values file to use instead of the one in the
                deployment assets.
            bmc_password (Optional[str]): BMC password to use instead of the admin password.
        """
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)

        admin_creds = sc_config.get_admin_credentials()
        install_file = install_values or sc_assets.get_install_file()
        bootstrap_file = bootstrap_values or sc_assets.get_bootstrap_file()
        # Get the subcloud bootstrap address
        boot_add = bootstrap_address or sc_config.get_first_controller().get_ip()
        bmc_pass = bmc_password or admin_creds.get_password()

        cmd = f"dcmanager subcloud deploy enroll {subcloud_name} --sysadmin-password {admin_creds.get_password()}"
        if not factory_restored:
            cmd += f" --bootstrap-address {boot_add} --bootstrap-values {bootstrap_file} --install-values {install_file} --bmc-password {bmc_pass}"

        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        if wait_for_status:
            success_status = "enroll-complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_enroll_with_error(
        self,
        subcloud_name: str,
        bootstrap_values: Optional[str] = None,
        install_values: Optional[str] = None,
        sysadmin_password: Optional[str] = None,
        bmc_password: Optional[str] = None,
        bootstrap_address: Optional[str] = None,
    ) -> Tuple[str, int]:
        """Runs 'dcmanager subcloud deploy enroll' and returns output and rc without asserting.

        Used for negative testing where the command is expected to be rejected.
        All parameters are optional to allow testing various missing-argument scenarios.

        Args:
            subcloud_name (str): Name of the subcloud to enroll.
            bootstrap_values (Optional[str]): Path to bootstrap values file.
            install_values (Optional[str]): Path to install values file.
            sysadmin_password (Optional[str]): Sysadmin password for the subcloud.
            bmc_password (Optional[str]): BMC password.
            bootstrap_address (Optional[str]): Bootstrap address of the subcloud.

        Returns:
            Tuple[str, int]: (output_str, return_code_int).
        """
        cmd = f"dcmanager subcloud deploy enroll {subcloud_name}"
        if sysadmin_password:
            cmd += f" --sysadmin-password {sysadmin_password}"
        if bootstrap_address:
            cmd += f" --bootstrap-address {bootstrap_address}"
        if bootstrap_values:
            cmd += f" --bootstrap-values {bootstrap_values}"
        if install_values:
            cmd += f" --install-values {install_values}"
        if bmc_password:
            cmd += f" --bmc-password {bmc_password}"
        output = self.ssh_connection.send(source_openrc(cmd))
        rc = self.ssh_connection.get_return_code()
        if isinstance(output, list):
            output = "\n".join(str(line).strip() for line in output)
        return output, rc

    def dcmanager_subcloud_deploy_resume(self, subcloud_name: str, wait_for_status: bool = True, install_file: Optional[str] = None):
        """Resumes the subcloud deployment using 'dcmanager subcloud deploy resume'.

        The --bootstrap-values option is only passed when bootstrap has not been executed yet,
        because dcmanager rejects it otherwise (e.g. when resuming from config-aborted).

        Args:
            subcloud_name (str): a str name for the subcloud.
            wait_for_status (bool): wheteher to check for status or not default is True
            install_file (Optional[str]): Remote install-values file to pass with --install-values. Omitted when None.
        """
        # Get the subcloud config
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        # Get the subcloud deployment assets
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
        bootstrap_file = sc_assets.get_bootstrap_file()
        deploy_file = sc_assets.get_deployment_config_file()
        admin_creds = sc_config.get_admin_credentials()

        # Get the subcloud bootstrap address
        boot_add = sc_config.get_first_controller().get_ip()
        # Execute the command
        subcloud_list_object = DcManagerSubcloudListKeywords(self.ssh_connection).get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name)
        cmd = f"dcmanager subcloud deploy resume {subcloud_name} --bootstrap-address {boot_add}"
        if subcloud_list_object.is_bootstrap_executed():
            get_logger().log_info(f"Subcloud {subcloud_name} deploy status is '{subcloud_list_object.get_deploy_status()}', bootstrap already executed: omitting --bootstrap-values")
        else:
            cmd += f" --bootstrap-values {bootstrap_file}"
        if install_file:
            cmd += f" --install-values {install_file}"
        cmd += f" --deploy-config {deploy_file} --sysadmin-password {admin_creds.get_password()} --bmc-password {sc_config.get_bm_password()} "
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)

        # validate subcloud status until complete
        if wait_for_status:
            success_status = "complete"
            dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(self.ssh_connection)
            dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, success_status)

    def dcmanager_subcloud_deploy_upload(self, update_deploy_params: bool = False, prestaging_images: bool = False, release_version: str = None) -> DcManagerSubcloudDeployShowOutput:
        """Uploads deployment files using dcmanager subcloud deploy upload command.

        Args:
            update_deploy_params (bool): Whether to update deploy parameters.
            prestaging_images (bool): Whether to include prestaging images file.
            release_version (str): The release version to use.

        Returns:
            DcManagerSubcloudDeployShowOutput: The output object containing the deployment upload details.

        Raises:
            Exception: If none of the parameters are provided.
        """
        if not update_deploy_params and not prestaging_images:
            raise Exception("At least one parameter must be provided: update_deploy_params, prestaging_images")

        cmd_parts = ["dcmanager subcloud deploy upload"]
        controller_deployment_assets = ConfigurationManager.get_deployment_assets_config().get_controller_deployment_assets()

        if update_deploy_params:
            cmd_parts.extend(["--deploy-playbook", controller_deployment_assets.get_deploy_playbook_file(), "--deploy-overrides", controller_deployment_assets.get_deploy_overrides_file(), "--deploy-chart", controller_deployment_assets.get_deploy_chart_file()])

        if prestaging_images:
            cmd_parts.extend(["--prestage-images", controller_deployment_assets.get_prestage_images_file()])

        if release_version:
            cmd_parts.extend(["--release", release_version])

        cmd = " ".join(cmd_parts)
        output = self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)
        return DcManagerSubcloudDeployShowOutput(output)

    def dcmanager_subcloud_deploy_upload_with_error(self, update_deploy_params: bool = False, prestaging_images: bool = False, release_version: str = None) -> str:
        """
        Upload deployment files using dcmanager subcloud deploy upload command (error handling version).

        Args:
            update_deploy_params (bool): Whether to update deploy parameters.
            prestaging_images (bool): Whether to include prestaging images file.
            release_version (str): The release version to use.

        Returns:
            str: Raw command output (for error validation).
        """
        cmd_parts = ["dcmanager subcloud deploy upload"]
        controller_deployment_assets = ConfigurationManager.get_deployment_assets_config().get_controller_deployment_assets()

        if update_deploy_params:
            cmd_parts.extend(["--deploy-playbook", controller_deployment_assets.get_deploy_playbook_file(), "--deploy-overrides", controller_deployment_assets.get_deploy_overrides_file(), "--deploy-chart", controller_deployment_assets.get_deploy_chart_file()])

        if prestaging_images:
            cmd_parts.extend(["--prestage-images", controller_deployment_assets.get_prestage_images_file()])

        if release_version:
            cmd_parts.extend(["--release", release_version])

        cmd = " ".join(cmd_parts)
        output = self.ssh_connection.send(source_openrc(cmd))
        if isinstance(output, list) and len(output) > 0:
            return "\n".join(line.strip() for line in output)
        return output.strip() if isinstance(output, str) else str(output)

    def dcmanager_subcloud_redeploy(self, subcloud_name: str, install_values: Optional[str] = None, wait_for_status: bool = True, release_id: Optional[str] = None) -> None:
        """Redeploys the subcloud using 'dcmanager subcloud redeploy'.

        Args:
            subcloud_name (str): subcloud name.
            install_values (Optional[str]): install-values.yml file path. Defaults to the install values file from deployment assets.
            wait_for_status (bool): If true, waits for a 'complete' status. Defaults to True.
            release_id (Optional[str]): Optional release ID to redeploy the subcloud with.
        """
        # Get the subcloud config
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
        sc_config = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name)
        sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
        if not install_values:
            install_values = sc_assets.get_install_file()
        admin_creds = sc_config.get_admin_credentials()
        # The redeploy reimages controller-0, so the controllers must be powered off first (same as deploy install).
        PowerKeywords(self.ssh_connection).power_off_subcloud(subcloud_name)
        cmd = f"dcmanager subcloud redeploy {subcloud_name} --install-values {install_values} --sysadmin-password {admin_creds.get_password()} --bmc-password {sc_config.get_bm_password()}"
        if release_id:
            cmd += f" --release {release_id}"
        self.ssh_connection.send(source_openrc(cmd))
        self.validate_success_return_code(self.ssh_connection)
        if wait_for_status:
            DcManagerSubcloudListKeywords(self.ssh_connection).validate_subcloud_status(subcloud_name, "complete")
