import json5


class USMConfig:
    """
    Encapsulates configuration for USM upgrade and patch operations.

    Call `validate_config()` after setting fields to ensure configuration consistency.
    """

    def __init__(self, config_path: str):
        """
        Load and parse the USM config file and validate contents.

        Args:
            config_path (str): Path to the JSON5 USM config file.

        Raises:
            FileNotFoundError: If the config file cannot be found.
            ValueError: If any required field is invalid.
        """
        try:
            with open(config_path) as f:
                usm_dict = json5.load(f)
        except FileNotFoundError:
            raise FileNotFoundError(f"Could not find USM config file: {config_path}")

        self.usm_operation_type = usm_dict.get("usm_operation_type", "upgrade")
        self.requires_reboot = usm_dict.get("requires_reboot", False)
        self.copy_from_remote = usm_dict.get("copy_from_remote", False)
        self.iso_path = usm_dict.get("iso_path", "")
        self.sig_path = usm_dict.get("sig_path", "")
        self.patch_path = usm_dict.get("patch_path", [])
        self.patch_dir = usm_dict.get("patch_dir", "")
        self.dest_dir = usm_dict.get("dest_dir", "/scratch/usm_files/")
        self.to_release_ids = usm_dict.get("to_release_ids", [])
        self.remote_server = usm_dict.get("remote_server", "")
        self.remote_username = usm_dict.get("remote_username", "")
        self.remote_password = usm_dict.get("remote_password", "")
        self.snapshot = usm_dict.get("snapshot", False)
        self.pre_upgrade_deploy = usm_dict.get("pre_upgrade_deploy", False)
        self.rollback = usm_dict.get("rollback", False)
        self.deploy_delete = usm_dict.get("deploy_delete", False)
        self.record_kpi = usm_dict.get("record_kpi", False)
        self.deployment_timeout_sec = usm_dict.get("deployment_timeout_sec", 9000)
        self.activation_timeout_sec = usm_dict.get("activation_timeout_sec", 3600)
        self.upgrade_arguments = usm_dict.get("upgrade_arguments", "")
        self.upload_poll_interval_sec = usm_dict.get("upload_poll_interval_sec", 30)
        self.upload_patch_timeout_sec = usm_dict.get("upload_patch_timeout_sec", 6000)
        self.upload_release_timeout_sec = usm_dict.get("upload_release_timeout_sec", 6000)
        self.precheck_timeout_sec = usm_dict.get("precheck_timeout_sec", 300)
        self.software_delete_timeout_sec = usm_dict.get("software_delete_timeout_sec", 300)
        self.deploy_delete_timeout_sec = usm_dict.get("deploy_delete_timeout_sec", 300)
        self.deploy_start_timeout_sec = usm_dict.get("deploy_start_timeout_sec", 1200)
        self.deploy_host_timeout_sec = usm_dict.get("deploy_host_timeout_sec", 1800)
        self.deploy_activate_timeout_sec = usm_dict.get("deploy_activate_timeout_sec", 600)
        self.deploy_complete_timeout_sec = usm_dict.get("deploy_complete_timeout_sec", 900)
        self.app_applied_timeout_sec = usm_dict.get("app_applied_timeout_sec", 2400)
        self.subcloud_group = usm_dict.get("subcloud_group", "Default")
        self.subcloud_name = usm_dict.get("subcloud_name", "None")
        self.max_parallel_subclouds = usm_dict.get("max_parallel_subclouds", "None")
        self.license_server = usm_dict.get("license_server", "")
        self.license_username = usm_dict.get("license_server_username", "")
        self.license_password = usm_dict.get("license_server_password", "")
        self.license_from_path = usm_dict.get("license_from_path", "")
        self.license_to_path = usm_dict.get("license_to_path", "/home/sysadmin/")
        self.docker_fs_size = usm_dict.get("docker_fs_size", 60)
        self.docker_distribution_fs_size = usm_dict.get("docker_distribution_fs_size", 60)
        self.cleanup_ignore_alarms = usm_dict.get("cleanup_ignore_alarms", ["900.020", "900.022", "900.023"])

        # VIM orchestration alarm restrictions
        self.alarm_restrictions = usm_dict.get("alarm_restrictions", "")

        # Combined Platform & Kubernetes upgrade flag
        self.combined_upgrade = usm_dict.get("combined_upgrade", False)

        # Instance action for VIM orchestration strategy ('stop-start' or 'migrate').
        # When None (not set), the flag is omitted from the CLI and the platform applies
        # its own default ('stop-start'). Set to 'migrate' in USM configs for DC labs
        # that have worker nodes with live VMs.
        self.instance_action = usm_dict.get("instance_action", None)

        # Metapackage deployment configuration: "None", "All", or list of metapackages
        self.metapackages = usm_dict.get("metapackages", "None")

        # Test patches configuration for per-test patch resolution
        self.test_patches = usm_dict.get("test_patches", None)

        # Compare tool options
        self.baseline_backup_path = usm_dict.get("baseline_backup_path", "")
        self.target_backup_path = usm_dict.get("target_backup_path", "")
        self.backup_compare_args = usm_dict.get("backup_compare_args", "")
        self.backup_compare_exclude_file = usm_dict.get("backup_compare_exclude_file", "")

        # Pre-upgrade setup (flat keys; each pre_upgrade_setup testcase reads only what it needs)
        self.scratch_fs_size = usm_dict.get("scratch_fs_size", 0)
        self.prestage_image_list = usm_dict.get("prestage_image_list", "")
        self.cpu_freq_mhz = usm_dict.get("cpu_freq_mhz", 2500)
        self.cpu_max_freq_min_percentage = usm_dict.get("cpu_max_freq_min_percentage", 60)
        self.health_gate_timeout_sec = usm_dict.get("health_gate_timeout_sec", 1800)
        self.health_gate_poll_interval_sec = usm_dict.get("health_gate_poll_interval_sec", 15)
        self.health_gate_alarm_clear_timeout_sec = usm_dict.get("health_gate_alarm_clear_timeout_sec", 120)
        self.health_gate_ignore_alarms = usm_dict.get("health_gate_ignore_alarms", ["750.006", "900.023", "900.001", "900.020", "900.022", "900.024", "280.002"])
        self.health_gate_ignore_health_checks = usm_dict.get("health_gate_ignore_health_checks", ["patch current", "No alarms", "PodSecurityPolicies"])

    def validate_config(self) -> None:
        """
        Validate config values for logical consistency.

        This includes:
        - Checking operation type is either 'upgrade' or 'patch'.
        - Ensuring expected release IDs are present.
        - Validating required fields for remote copy.
        - Confirming ISO/SIG or patch fields based on operation type.
        - Validating timeout values are positive integers.

        Raises:
            ValueError: If any config field is missing or inconsistent.
        """
        if self.usm_operation_type not in ("upgrade", "patch"):
            raise ValueError("Invalid usm_operation_type: must be 'upgrade' or 'patch'")

        if not isinstance(self.to_release_ids, list) or not self.to_release_ids:
            raise ValueError("to_release_ids must be a non-empty list")

        if self.copy_from_remote:
            if not (self.remote_server and self.remote_username and self.remote_password):
                raise ValueError("Remote server credentials required when copy_from_remote is true")

        if self.usm_operation_type == "upgrade":
            if not self.iso_path or not self.sig_path:
                raise ValueError("Upgrade requires iso_path and sig_path")

        if self.usm_operation_type == "patch":
            if not isinstance(self.patch_path, list) or not self.patch_path or not self.self.patch_dir:
                raise ValueError("Patch requires either patch_path or patch_dir")

        # Validate timeout values
        if self.deployment_timeout_sec <= 0:
            raise ValueError("deployment_timeout_sec must be positive")
        if self.activation_timeout_sec <= 0:
            raise ValueError("activation_timeout_sec must be positive")
        if self.upload_patch_timeout_sec <= 0:
            raise ValueError("upload_patch_timeout_sec must be positive")
        if self.upload_release_timeout_sec <= 0:
            raise ValueError("upload_release_timeout_sec must be positive")
        if self.upload_poll_interval_sec <= 0:
            raise ValueError("upload_poll_interval_sec must be positive")

    def get_usm_operation_type(self) -> str:
        """Get the USM operation type.

        Returns:
            str: Either "upgrade" or "patch".
        """
        return self.usm_operation_type

    def set_usm_operation_type(self, value: str) -> None:
        """Set the USM operation type.

        Args:
            value (str): Either "upgrade" or "patch".
        """
        self.usm_operation_type = value

    def get_requires_reboot(self) -> bool:
        """Get whether a reboot is required after operation.

        Returns:
            bool: True if a reboot is required.
        """
        return self.requires_reboot

    def set_requires_reboot(self, value: bool) -> None:
        """Set whether a reboot is required after operation.

        Args:
            value (bool): True if reboot is required.
        """
        self.requires_reboot = value

    def get_copy_from_remote(self) -> bool:
        """Check if files should be copied from a remote server.

        Returns:
            bool: True if ISO/SIG or patch files should be pulled from a remote build server.
        """
        return self.copy_from_remote

    def set_copy_from_remote(self, value: bool) -> None:
        """Specify whether to copy files from a remote build server.

        Args:
            value (bool): True to copy files from remote, False if they already exist on the controller.
        """
        self.copy_from_remote = value

    def get_iso_path(self) -> str:
        """Get the path to the ISO file.

        Returns:
            str: Absolute path to the ISO file for upgrade.
        """
        return self.iso_path

    def set_iso_path(self, value: str) -> None:
        """Set the path to the ISO file.

        Args:
            value (str): Absolute path to the ISO file.
        """
        self.iso_path = value

    def get_sig_path(self) -> str:
        """Get the path to the signature file.

        Returns:
            str: Absolute path to the SIG file.
        """
        return self.sig_path

    def set_sig_path(self, value: str) -> None:
        """Set the path to the signature file.

        Args:
            value (str): Absolute path to the SIG file.
        """
        self.sig_path = value

    def get_patch_path(self) -> list[str]:
        """Get the path list to patch files.

        Returns:
            list[str]: Absolute path list to .patch files.
        """
        return self.patch_path

    def set_patch_path(self, value: list[str]) -> None:
        """Set the path to a single patch file.

        Args:
            value (list[str]): One or more absolute path to patch file.
        """
        self.patch_path = value

    def get_patch_dir(self) -> str:
        """Get the path to a patch directory.

        Returns:
            str: Directory containing multiple .patch files.
        """
        return self.patch_dir

    def set_patch_dir(self, value: str) -> None:
        """Set the path to a patch directory.

        Args:
            value (str): Directory containing multiple .patch files.
        """
        self.patch_dir = value

    def get_dest_dir(self) -> str:
        """Get the destination directory on the controller.

        Returns:
            str: Directory where ISO/SIG or patch files will be copied.
        """
        return self.dest_dir

    def set_dest_dir(self, value: str) -> None:
        """Set the destination directory on the controller.

        Args:
            value (str): Path on controller where files will be copied.
        """
        self.dest_dir = value

    def get_to_release_ids(self) -> list[str]:
        """Get the expected release IDs.

        Returns:
            list[str]: List of release versions used to validate success.
        """
        return self.to_release_ids

    def set_to_release_ids(self, value: list[str]) -> None:
        """Set the expected release IDs.

        Args:
            value (list[str]): One or more release version strings.
        """
        self.to_release_ids = value

    def get_remote_server(self) -> str:
        """Get the remote server address.

        Returns:
            str: Hostname or IP of the remote server.
        """
        return self.remote_server

    def set_remote_server(self, value: str) -> None:
        """Set the remote server address.

        Args:
            value (str): Hostname or IP of the remote server.
        """
        self.remote_server = value

    def get_remote_username(self) -> str:
        """Get the remote username.

        Returns:
            str: Username for authenticating with the remote server.
        """
        return self.remote_username

    def set_remote_username(self, value: str) -> None:
        """Set the remote username.

        Args:
            value (str): Username for authenticating with the remote server.
        """
        self.remote_username = value

    def get_remote_password(self) -> str:
        """Get the remote password.

        Returns:
            str: Password for authenticating with the remote server.
        """
        return self.remote_password

    def set_remote_password(self, value: str) -> None:
        """Set the remote password.

        Args:
            value (str): Password for authenticating with the remote server.
        """
        self.remote_password = value

    def get_snapshot(self) -> bool:
        """Check if snapshot is enabled.

        Returns:
            bool: True if snapshot enabled, False otherwise.
        """
        return self.snapshot

    def set_snapshot(self, value: bool) -> None:
        """Set if snapshot is enabled.

        Args:
            value (bool): True if snapshot enabled, False otherwise.
        """
        self.snapshot = value

    def get_pre_upgrade_deploy(self) -> bool:
        """Check if pre-upgrade-deploy flag is enabled.

        Returns:
            bool: True if pre-upgrade-deploy enabled, False otherwise.
        """
        return self.pre_upgrade_deploy

    def set_pre_upgrade_deploy(self, value: bool) -> None:
        """Set if pre-upgrade-deploy flag is enabled.

        Args:
            value (bool): True if pre-upgrade-deploy enabled, False otherwise.
        """
        self.pre_upgrade_deploy = value

    def get_rollback(self) -> bool:
        """Check if rollback is enabled.

        Returns:
            bool: True if rollback enabled, False otherwise.
        """
        return self.rollback

    def set_rollback(self, value: bool) -> None:
        """Set if rollback is enabled.

        Args:
            value (bool): True if rollback enabled, False otherwise.
        """
        self.rollback = value

    def get_deploy_delete(self) -> bool:
        """Check if deploy delete flag is enabled.

        Returns:
            bool: True if deploy delete is enabled, False otherwise.
        """
        return self.deploy_delete

    def set_deploy_delete(self, value: bool) -> None:
        """Set if deploy delete flag is enabled.

        Args:
            value (bool): True if deploy delete is enabled, False otherwise.
        """
        self.deploy_delete = value

    def get_record_kpi(self) -> bool:
        """Check if KPI recording is enabled.

        Returns:
            bool: True if KPI recording is enabled, False otherwise.
        """
        return self.record_kpi

    def set_record_kpi(self, value: bool) -> None:
        """Set if KPI recording is enabled.

        Args:
            value (bool): True if KPI recording is enabled, False otherwise.
        """
        self.record_kpi = value

    def get_deployment_timeout_sec(self) -> int:
        """Get the deployment timeout in seconds.

        Returns:
            int: Deployment timeout in seconds.
        """
        return self.deployment_timeout_sec

    def set_deployment_timeout_sec(self, value: int) -> None:
        """Set the deployment timeout in seconds.

        Args:
            value (int): Deployment timeout in seconds.
        """
        self.deployment_timeout_sec = value

    def get_activation_timeout_sec(self) -> int:
        """Get the activation timeout in seconds.

        Returns:
            int: Activation timeout in seconds.
        """
        return self.activation_timeout_sec

    def set_activation_timeout_sec(self, value: int) -> None:
        """Set the activation timeout in seconds.

        Args:
            value (int): Activation timeout in seconds.
        """
        self.activation_timeout_sec = value

    def get_upgrade_arguments(self) -> str:
        """Get optional CLI arguments for upload or upgrade.

        Returns:
            str: Extra CLI flags like "--force".
        """
        return self.upgrade_arguments

    def set_upgrade_arguments(self, value: str) -> None:
        """Set optional CLI arguments for upload or upgrade.

        Args:
            value (str): Extra CLI flags like "--force".
        """
        self.upgrade_arguments = value

    def get_upload_poll_interval_sec(self) -> int:
        """Get polling interval for upload progress.

        Returns:
            int: Number of seconds between upload status checks.
        """
        return self.upload_poll_interval_sec

    def set_upload_poll_interval_sec(self, value: int) -> None:
        """Set polling interval for upload progress.

        Args:
            value (int): Number of seconds between upload status checks.
        """
        self.upload_poll_interval_sec = value

    def get_upload_patch_timeout_sec(self) -> int:
        """Get timeout duration for patch upload completion.

        Returns:
            int: Maximum seconds to wait for patch upload to complete.
        """
        return self.upload_patch_timeout_sec

    def set_upload_patch_timeout_sec(self, value: int) -> None:
        """Set timeout duration for patch upload completion.

        Args:
            value (int): Maximum seconds to wait for patch upload to complete.
        """
        self.upload_patch_timeout_sec = value

    def get_upload_release_timeout_sec(self) -> int:
        """Get timeout duration for release upload completion.

        Returns:
            int: Maximum seconds to wait for release upload to complete.
        """
        return self.upload_release_timeout_sec

    def set_upload_release_timeout_sec(self, value: int) -> None:
        """Set timeout duration for release upload completion.

        Args:
            value (int): Maximum seconds to wait for release upload to complete.
        """
        self.upload_release_timeout_sec = value

    def get_precheck_timeout_sec(self) -> int:
        """Get timeout duration for deploy precheck completion.

        Returns:
            int: Maximum seconds to wait for deploy precheck to complete.
        """
        return self.precheck_timeout_sec

    def set_precheck_timeout_sec(self, value: int) -> None:
        """Set timeout duration for release upload completion.

        Args:
            value (int): Maximum seconds to wait for release upload to complete.
        """
        self.precheck_timeout_sec = value

    def get_software_delete_timeout_sec(self) -> int:
        """Get timeout duration for software delete completion.

        Returns:
            int: Maximum seconds to wait for software delete to complete.
        """
        return self.software_delete_timeout_sec

    def get_docker_fs_size(self) -> int:
        """Get the docker filesystem size.

        Returns:
            int: Docker filesystem size in GB.
        """
        return self.docker_fs_size

    def set_docker_fs_size(self, value: int) -> None:
        """Set the docker filesystem size.

        Args:
            value (int): Docker filesystem size in GB.
        """
        self.docker_fs_size = value

    def get_docker_distribution_fs_size(self) -> int:
        """Get the docker-distribution controller filesystem size.

        Returns:
            int: Docker-distribution filesystem size in GB.
        """
        return self.docker_distribution_fs_size

    def set_docker_distribution_fs_size(self, value: int) -> None:
        """Set the docker-distribution controller filesystem size.

        Args:
            value (int): Docker-distribution filesystem size in GB.
        """
        self.docker_distribution_fs_size = value

    def set_software_delete_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software delete completion.

        Args:
            value (int): Maximum seconds to wait for software delete to complete.
        """
        self.software_delete_timeout_sec = value

    def get_deploy_delete_timeout_sec(self) -> int:
        """Get timeout duration for software deploy delete completion.

        Returns:
            int: Maximum seconds to wait for software deploy delete to complete.
        """
        return self.deploy_delete_timeout_sec

    def set_deploy_delete_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software deploy delete completion.

        Args:
            value (int): Maximum seconds to wait for software deploy delete to complete.
        """
        self.deploy_delete_timeout_sec = value

    def get_deploy_start_timeout_sec(self) -> int:
        """Get timeout duration for software deploy start completion.

        Returns:
            int: Maximum seconds to wait for software deploy start to complete.
        """
        return self.deploy_start_timeout_sec

    def set_deploy_start_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software deploy start completion.

        Args:
            value (int): Maximum seconds to wait for software deploy start to complete.
        """
        self.deploy_start_timeout_sec = value

    def get_subcloud_group(self) -> str:
        """Get the subcloud group name.

        Returns:
            str: The subcloud group name, or None if not specified.
        """
        return self.subcloud_group

    def set_subcloud_group(self, value: str) -> None:
        """Set the subcloud group name.

        Args:
            value (str): The subcloud group name.
        """
        self.subcloud_group = value

    def get_subcloud_name(self) -> str:
        """Get the subcloud name.

        Returns:
            str: The subcloud name.
        """
        return self.subcloud_name

    def set_subcloud_name(self, value: str) -> None:
        """Set the subcloud name.

        Args:
            value (str): The subcloud name.
        """
        self.subcloud_name = value

    def get_max_parallel_subclouds(self) -> int:
        """Get the maximum number of subclouds to deploy in parallel.

        Returns:
            int: Maximum parallel subclouds, or None if not specified.
        """
        if self.max_parallel_subclouds == "None":
            return None
        return int(self.max_parallel_subclouds)

    def set_max_parallel_subclouds(self, value: str) -> None:
        """Set the maximum number of subclouds to deploy in parallel.

        Args:
            value (str): Maximum parallel subclouds, or "None" to use dcmanager default.
        """
        self.max_parallel_subclouds = value

    def get_deploy_host_timeout_sec(self) -> int:
        """Get timeout duration for software deploy host completion.

        Returns:
            int: Maximum seconds to wait for software deploy host to complete.
        """
        return self.deploy_host_timeout_sec

    def set_deploy_host_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software deploy host completion.

        Args:
            value (int): Maximum seconds to wait for software deploy host to complete.
        """
        self.deploy_host_timeout_sec = value

    def get_deploy_activate_timeout_sec(self) -> int:
        """Get timeout duration for software deploy activate completion.

        Returns:
            int: Maximum seconds to wait for software deploy activate to complete.
        """
        return self.deploy_activate_timeout_sec

    def set_deploy_activate_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software deploy activate completion.

        Args:
            value (int): Maximum seconds to wait for software deploy activate to complete.
        """
        self.deploy_activate_timeout_sec = value

    def get_deploy_complete_timeout_sec(self) -> int:
        """Get timeout duration for software deploy complete completion.

        Returns:
            int: Maximum seconds to wait for software deploy complete to finish.
        """
        return self.deploy_complete_timeout_sec

    def set_deploy_complete_timeout_sec(self, value: int) -> None:
        """Set timeout duration for software deploy complete completion.

        Args:
            value (int): Maximum seconds to wait for software deploy complete to finish.
        """
        self.deploy_complete_timeout_sec = value

    def get_app_applied_timeout_sec(self) -> int:
        """Get timeout duration for a platform application to reach 'applied'.

        Longer than the 300s default used at baseline because 'software deploy activate'
        re-applies the platform applications, so an application can stay in 'applying' for
        considerably more than five minutes without anything being wrong.

        Returns:
            int: Maximum seconds to wait for an application to report 'applied'.
        """
        return self.app_applied_timeout_sec

    def set_app_applied_timeout_sec(self, value: int) -> None:
        """Set timeout duration for a platform application to reach 'applied'.

        Args:
            value (int): Maximum seconds to wait for an application to report 'applied'.
        """
        self.app_applied_timeout_sec = value

    def get_license_server(self) -> str:
        """Get the server address where the license file is located.

        Returns:
            str: Hostname or IP of the server where the license file is located.
        """
        return self.license_server

    def set_license_server(self, value: str) -> None:
        """Set the server address where the license file is located.

        Args:
            value (str): Hostname or IP of the server where the license file is located.
        """
        self.license_server = value

    def get_license_username(self) -> str:
        """Get the server username where the license file is located.

        Returns:
            str: Username for authenticating with the license server.
        """
        return self.license_username

    def set_license_username(self, value: str) -> None:
        """Set the server username where the license file is located.

        Args:
            value (str): Username for authenticating with the license server.
        """
        self.license_username = value

    def get_license_password(self) -> str:
        """Get the server password where the license file is located.

        Returns:
            str: Password for authenticating with the license server.
        """
        return self.license_password

    def set_license_password(self, value: str) -> None:
        """Set the remote password.

        Args:
            value (str): Password for authenticating with the remote server.
        """
        self.license_password = value

    def get_license_from_path(self) -> str:
        """Get the path where the license file is located.

        Returns:
            str: Absolute path where the license file is located.
        """
        return self.license_from_path

    def set_license_from_path(self, value: str) -> None:
        """Set the path where the license file is located.

        Args:
            value (str): Absolute path where the license file is located.
        """
        self.license_from_path = value

    def get_license_to_path(self) -> str:
        """Get the path destination to the license file.

        Returns:
            str: Absolute path destination to the license file.
        """
        return self.license_to_path

    def set_license_to_path(self, value: str) -> None:
        """Set the path destination to the license file.

        Args:
            value (str): Absolute path destination to the license file.
        """
        self.license_to_path = value

    def get_cleanup_ignore_alarms(self) -> list[str]:
        """Get the list of alarm IDs to ignore during cleanup.

        Returns:
            list[str]: List of alarm IDs to ignore.
        """
        return self.cleanup_ignore_alarms

    def set_cleanup_ignore_alarms(self, value: list[str]) -> None:
        """Set the list of alarm IDs to ignore during cleanup.

        Args:
            value (list[str]): List of alarm IDs to ignore.
        """
        self.cleanup_ignore_alarms = value

    def get_alarm_restrictions(self) -> str:
        """Get the alarm restriction level for VIM orchestration.

        Returns:
            str: Alarm restriction level ('strict', 'relaxed', 'permissive', or '' for default).
        """
        return self.alarm_restrictions

    def set_alarm_restrictions(self, value: str) -> None:
        """Set the alarm restriction level for VIM orchestration.

        Args:
            value (str): Alarm restriction level ('strict', 'relaxed', 'permissive', or '').
        """
        self.alarm_restrictions = value

    def get_combined_upgrade(self) -> bool:
        """Get the combined Platform & Kubernetes upgrade flag.

        When enabled, VIM strategy create will include --kube-upgrade=<target_k8s_version>
        to perform a combined Platform and Kubernetes upgrade in a single orchestration pass.

        Returns:
            bool: True if combined P&K upgrade is enabled.
        """
        return self.combined_upgrade

    def set_combined_upgrade(self, value: bool) -> None:
        """Set the combined Platform & Kubernetes upgrade flag.

        Args:
            value (bool): True to enable combined P&K upgrade.
        """
        self.combined_upgrade = value

    def get_instance_action(self) -> str:
        """Get the instance action for VIM orchestration strategy.

        Controls how running VMs are handled on a worker host before it is
        locked for upgrade.  When None (not set in the config file), the
        ``--instance-action`` flag is omitted from the CLI and the platform
        applies its own default ('stop-start').

        Returns:
            str: 'migrate', 'stop-start', or None if not configured.
        """
        return self.instance_action

    def set_instance_action(self, value: str) -> None:
        """Set the instance action for VIM orchestration strategy.

        Args:
            value (str): 'migrate', 'stop-start', or None to let the platform
                apply its default.
        """
        self.instance_action = value

    def get_metapackages(self) -> str | list[str]:
        """Get the metapackage deployment configuration.

        Returns:
            str | list[str]: "None" to skip, "All" to deploy all available,
                or a list of metapackage release names to deploy selectively.
        """
        return self.metapackages

    def set_metapackages(self, value: str | list[str]) -> None:
        """Set the metapackage deployment configuration.

        Args:
            value (str | list[str]): "None" to skip, "All" to deploy all available,
                or a list of metapackage release names to deploy selectively.
        """
        self.metapackages = value

    def get_test_patches(self) -> dict | None:
        """Get the test_patches configuration section.

        Returns:
            dict | None: The test_patches config dict, or None if not configured.
        """
        return self.test_patches

    def get_excluded_suffixes(self) -> list[str]:
        """Get the list of patch suffixes excluded for this branch.

        Returns:
            list[str]: Suffixes that should be skipped, or empty list if none.
        """
        if not self.test_patches:
            return []
        return self.test_patches.get("excluded_suffixes", [])

    def get_test_patch_single_release_id(self) -> str:
        """Get the single (base) release ID from test_patches config.

        Returns:
            str: The single_release_id value.

        Raises:
            ValueError: If test_patches is not configured or missing single_release_id.
        """
        if not self.test_patches:
            raise ValueError("test_patches section not configured")
        release_id = self.test_patches.get("single_release_id", "")
        if not release_id:
            raise ValueError("single_release_id not set in test_patches config")
        return release_id

    def resolve_test_patch_path(self, suffix: str) -> str:
        """Resolve the full patch file path for a given suffix.

        Constructs the path as: {base_dir}/{prefix}-{actual_suffix}.patch, where
        actual_suffix is the value from the optional "suffix_map" if present.
        The suffix_map allows config-only remapping when patch names change
        between releases (e.g. the 26.10 patch set renames several suffixes).

        Args:
            suffix (str): Patch type suffix (e.g., "logmgmt-rr", "logmgmt-insvc").

        Returns:
            str: Full absolute path to the patch file.

        Raises:
            ValueError: If test_patches is not configured.
        """
        if not self.test_patches:
            raise ValueError("test_patches section not configured")
        base_dir = self.test_patches.get("base_dir", "")
        prefix = self.test_patches.get("prefix", "")
        # Check for suffix mapping (allows config-only remapping when patch names change)
        suffix_map = self.test_patches.get("suffix_map", {})
        actual_suffix = suffix_map.get(suffix, suffix)
        return f"{base_dir}/{prefix}-{actual_suffix}.patch"

    def resolve_dependent_patch_paths(self) -> list[str]:
        """Resolve full paths for all dependent patches.

        Returns:
            list[str]: List of absolute paths to dependent patch files.

        Raises:
            ValueError: If test_patches or dependent_patches is not configured.
        """
        if not self.test_patches:
            raise ValueError("test_patches section not configured")
        base_dir = self.test_patches.get("base_dir", "")
        dependent_prefix = self.test_patches.get("dependent_prefix", "")
        dependents = self.test_patches.get("dependent_patches", [])
        if not dependents:
            raise ValueError("dependent_patches not configured in test_patches")
        return [f"{base_dir}/{dependent_prefix}.{dep['suffix']}.patch" for dep in dependents]

    def resolve_dependent_release_ids(self) -> list[str]:
        """Resolve release IDs for all dependent patches.

        Returns:
            list[str]: List of release IDs in dependency order.

        Raises:
            ValueError: If test_patches or dependent_patches is not configured.
        """
        if not self.test_patches:
            raise ValueError("test_patches section not configured")
        dependents = self.test_patches.get("dependent_patches", [])
        if not dependents:
            raise ValueError("dependent_patches not configured in test_patches")
        return [dep["release_id"] for dep in dependents]

    def get_baseline_backup_path(self) -> str:
        """Get the path to the baseline backup tar/tgz for comparison.

        Returns:
            str: Absolute path to the baseline backup file.
        """
        return self.baseline_backup_path

    def set_baseline_backup_path(self, value: str) -> None:
        """Set the path to the baseline backup tar/tgz for comparison.

        Args:
            value (str): Absolute path to the baseline backup file.
        """
        self.baseline_backup_path = value

    def get_target_backup_path(self) -> str:
        """Get the path to the target backup tar/tgz for comparison.

        Returns:
            str: Absolute path to the target backup file, or empty for running system mode.
        """
        return self.target_backup_path

    def set_target_backup_path(self, value: str) -> None:
        """Set the path to the target backup tar/tgz for comparison.

        Args:
            value (str): Absolute path to the target backup file.
        """
        self.target_backup_path = value

    def get_backup_compare_args(self) -> str:
        """Get additional CLI arguments for backup-compare.py.

        Returns:
            str: Extra CLI flags (e.g. "--verbose --raw --cache").
        """
        return self.backup_compare_args

    def set_backup_compare_args(self, value: str) -> None:
        """Set additional CLI arguments for backup-compare.py.

        Args:
            value (str): Extra CLI flags (e.g. "--verbose --raw --cache").
        """
        self.backup_compare_args = value

    def get_backup_compare_exclude_file(self) -> str:
        """Get the path to the YAML exclude file for backup-compare.py.

        Returns:
            str: Path to YAML file with paths to exclude, or empty if not set.
        """
        return self.backup_compare_exclude_file

    def set_backup_compare_exclude_file(self, value: str) -> None:
        """Set the path to the YAML exclude file for backup-compare.py.

        Args:
            value (str): Path to YAML file with paths to exclude.
        """
        self.backup_compare_exclude_file = value

    def get_scratch_fs_size(self) -> int:
        """Get the scratch fs size.

        Returns:
            int: Scratch filesystem size in GB; 0/empty means the scratch resize is skipped.
        """
        return self.scratch_fs_size

    def set_scratch_fs_size(self, value: int) -> None:
        """Set the scratch fs size.

        Args:
            value (int): Scratch filesystem size in GB; 0/empty means the scratch resize is skipped.
        """
        self.scratch_fs_size = value

    def get_prestage_image_list(self) -> str:
        """Get the prestage image list.

        Returns:
            str: Path (absolute or relative to the repo root) of the YAML image list to prestage; empty skips prestaging.
        """
        return self.prestage_image_list

    def set_prestage_image_list(self, value: str) -> None:
        """Set the prestage image list.

        Args:
            value (str): Path (absolute or relative to the repo root) of the YAML image list to prestage; empty skips prestaging.
        """
        self.prestage_image_list = value

    def get_cpu_freq_mhz(self) -> int:
        """Get the cpu freq mhz.

        Returns:
            int: Value for max_cpu_mhz_configured on controller-0, in MHz.
        """
        return self.cpu_freq_mhz

    def set_cpu_freq_mhz(self, value: int) -> None:
        """Set the cpu freq mhz.

        Args:
            value (int): Value for max_cpu_mhz_configured on controller-0, in MHz.
        """
        self.cpu_freq_mhz = value

    def get_cpu_max_freq_min_percentage(self) -> int:
        """Get the cpu max freq min percentage.

        Returns:
            int: Value for the platform cpu_max_freq_min_percentage service parameter.
        """
        return self.cpu_max_freq_min_percentage

    def set_cpu_max_freq_min_percentage(self, value: int) -> None:
        """Set the cpu max freq min percentage.

        Args:
            value (int): Value for the platform cpu_max_freq_min_percentage service parameter.
        """
        self.cpu_max_freq_min_percentage = value

    def get_health_gate_timeout_sec(self) -> int:
        """Get the health gate timeout sec.

        Returns:
            int: Maximum seconds the pre-upgrade health gate waits for the system to be healthy.
        """
        return self.health_gate_timeout_sec

    def set_health_gate_timeout_sec(self, value: int) -> None:
        """Set the health gate timeout sec.

        Args:
            value (int): Maximum seconds the pre-upgrade health gate waits for the system to be healthy.
        """
        self.health_gate_timeout_sec = value

    def get_health_gate_poll_interval_sec(self) -> int:
        """Get the health gate poll interval sec.

        Returns:
            int: Seconds between health gate polls.
        """
        return self.health_gate_poll_interval_sec

    def set_health_gate_poll_interval_sec(self, value: int) -> None:
        """Set the health gate poll interval sec.

        Args:
            value (int): Seconds between health gate polls.
        """
        self.health_gate_poll_interval_sec = value

    def get_health_gate_alarm_clear_timeout_sec(self) -> int:
        """Get the health gate alarm clear timeout sec.

        Returns:
            int: Seconds the health gate waits for alarms to clear before failing.
        """
        return self.health_gate_alarm_clear_timeout_sec

    def set_health_gate_alarm_clear_timeout_sec(self, value: int) -> None:
        """Set the health gate alarm clear timeout sec.

        Args:
            value (int): Seconds the health gate waits for alarms to clear before failing.
        """
        self.health_gate_alarm_clear_timeout_sec = value

    def get_health_gate_ignore_alarms(self) -> list[str]:
        """Get the health gate ignore alarms.

        Returns:
            list[str]: Alarm IDs tolerated by the health gate.
        """
        return self.health_gate_ignore_alarms

    def set_health_gate_ignore_alarms(self, value: list[str]) -> None:
        """Set the health gate ignore alarms.

        Args:
            value (list[str]): Alarm IDs tolerated by the health gate.
        """
        self.health_gate_ignore_alarms = value

    def get_health_gate_ignore_health_checks(self) -> list[str]:
        """Get the health gate ignore health checks.

        Returns:
            list[str]: Case-insensitive substrings of 'system health-query' checks tolerated by the health gate.
        """
        return self.health_gate_ignore_health_checks

    def set_health_gate_ignore_health_checks(self, value: list[str]) -> None:
        """Set the health gate ignore health checks.

        Args:
            value (list[str]): Case-insensitive substrings of 'system health-query' checks tolerated by the health gate.
        """
        self.health_gate_ignore_health_checks = value
