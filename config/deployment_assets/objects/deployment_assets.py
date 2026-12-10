from typing import Dict, List


class DeploymentAssets:
    """
    Class for DeploymentAssets object
    """

    # Playbook variables that 'migrate_sx_to_dx.yml' always needs. The admin and storage networks
    # (admin_*, storage_*) are only needed when those networks are configured, so they are optional.
    SX_TO_DX_REQUIRED_OVERRIDES = (
        "external_oam_node_0_address",
        "external_oam_node_1_address",
        "external_oam_addrpool_name",
        "management_node_0_address",
        "management_node_1_address",
        "management_addrpool_name",
        "cluster_host_node_0_address",
        "cluster_host_node_1_address",
        "cluster_host_addrpool_name",
        "pxeboot_node_0_address",
        "pxeboot_node_1_address",
        "pxeboot_addrpool_name",
    )

    def __init__(self, controller_name: str, deployment_assets_dict: Dict[str, str]):
        """
        Constructor

        Args:
            controller_name (str): name of the controller where file is present
            deployment_assets_dict (Dict[str, str]): Dictionary version of the deployment_assets config for controllers or a given subcloud.
        """
        self.controller_name = controller_name

        self.bootstrap_file = None
        if "bootstrap_file" in deployment_assets_dict:
            self.bootstrap_file = deployment_assets_dict["bootstrap_file"]

        self.deployment_config_file = None
        if "deployment_config_file" in deployment_assets_dict:
            self.deployment_config_file = deployment_assets_dict["deployment_config_file"]

        self.install_file = None
        if "install_file" in deployment_assets_dict:
            self.install_file = deployment_assets_dict["install_file"]

        self.docker_ca_file = None
        if "docker_ca_file" in deployment_assets_dict:
            self.docker_ca_file = deployment_assets_dict["docker_ca_file"]

        self.deploy_playbook_file = None
        if "deploy_playbook_file" in deployment_assets_dict:
            self.deploy_playbook_file = deployment_assets_dict["deploy_playbook_file"]

        self.deploy_overrides_file = None
        if "deploy_overrides_file" in deployment_assets_dict:
            self.deploy_overrides_file = deployment_assets_dict["deploy_overrides_file"]

        self.deploy_chart_file = None
        if "deploy_chart_file" in deployment_assets_dict:
            self.deploy_chart_file = deployment_assets_dict["deploy_chart_file"]

        self.prestage_images_file = None
        if "prestage_images_file" in deployment_assets_dict:
            self.prestage_images_file = deployment_assets_dict["prestage_images_file"]

        # Size in GiB of the Rook-Ceph floating monitor ('ceph-float') added after the migration, when the subcloud uses Rook-Ceph.
        self.rook_ceph_floating_monitor_size = None
        if "rook_ceph_floating_monitor_size" in deployment_assets_dict:
            self.rook_ceph_floating_monitor_size = int(deployment_assets_dict["rook_ceph_floating_monitor_size"])

        # Non-secret playbook variables for 'migrate_sx_to_dx.yml' (node addresses and address pool names).
        # They live here, not in the lab config, because the lab capability scanner rewrites the lab config.
        self.sx_to_dx_migration_overrides = {}
        if "sx_to_dx_migration_overrides" in deployment_assets_dict:
            self.sx_to_dx_migration_overrides = dict(deployment_assets_dict["sx_to_dx_migration_overrides"] or {})

        # Path to the shared JCNR cloud-init-config bundle; set only for a JCNR
        # enrollment.
        self.cloud_init_config_dir = None
        if "cloud_init_config_dir" in deployment_assets_dict:
            self.cloud_init_config_dir = deployment_assets_dict["cloud_init_config_dir"]

        # Path to this subcloud's JCNR configlet, overlaid onto the bundle at enroll.
        self.cloud_init_configlet_file = None
        if "cloud_init_configlet_file" in deployment_assets_dict:
            self.cloud_init_configlet_file = deployment_assets_dict["cloud_init_configlet_file"]

    def get_cloud_init_config_dir(self) -> str:
        """Getter for the generic JCNR cloud-init-config bundle dir (on the SC).

        Returns:
            str: The bundle dir path, or None if not configured.
        """
        return self.cloud_init_config_dir.strip() if self.cloud_init_config_dir else self.cloud_init_config_dir

    def get_cloud_init_configlet_file(self) -> str:
        """Getter for this subcloud's JCNR configlet file (on the SC).

        Returns:
            str: The configlet file path, or None if not configured.
        """
        return self.cloud_init_configlet_file.strip() if self.cloud_init_configlet_file else self.cloud_init_configlet_file

    def get_bootstrap_file(self) -> str:
        """
        Getter for the boostrap_file

        Returns (str): boostrap_file
        """
        return self.bootstrap_file.strip() if self.bootstrap_file else self.bootstrap_file

    def get_deployment_config_file(self) -> str:
        """
        Getter for the deployment_config_file

        Returns (str): deployment_config_file
        """
        return self.deployment_config_file.strip()

    def get_rook_ceph_floating_monitor_size(self) -> int:
        """Getter for the size of the Rook-Ceph floating monitor to add after the AIO-SX to AIO-DX migration.

        Returns:
            int: The size in GiB, or None if not configured.
        """
        return self.rook_ceph_floating_monitor_size

    def get_sx_to_dx_migration_overrides(self) -> Dict[str, str]:
        """Getter for the non-secret playbook variables of the AIO-SX to AIO-DX migration.

        Returns:
            Dict[str, str]: A copy of the overrides, such as external_oam_node_0_address or management_addrpool_name.
        """
        return dict(self.sx_to_dx_migration_overrides)

    def get_missing_sx_to_dx_migration_keys(self) -> List[str]:
        """Get the settings that are required for the AIO-SX to AIO-DX migration but not configured.

        Returns:
            List[str]: Names of the missing settings. Empty if everything required is configured.
        """
        missing = []
        for key in self.SX_TO_DX_REQUIRED_OVERRIDES:
            value = self.sx_to_dx_migration_overrides.get(key)
            if not value or not str(value).strip():
                missing.append(f"sx_to_dx_migration_overrides.{key}")
        return missing

    def get_install_file(self) -> str:
        """
        Getter for the install_file

        Returns (str): install_file
        """
        return self.install_file.strip()

    def get_docker_ca_file(self) -> str:
        """
        Getter for the docker_ca_file

        Returns (str): docker_ca_file
        """
        return self.docker_ca_file.strip()

    def get_controller_name(self) -> str:
        """
        Getter for the controller_name

        Returns (str): controller_name
        """
        return self.controller_name

    def get_deploy_playbook_file(self) -> str:
        """
        Getter for the deploy_playbook_file

        Returns (str): deploy_playbook_file
        """
        return self.deploy_playbook_file.strip()

    def get_deploy_overrides_file(self) -> str:
        """
        Getter for the deploy_overrides_file

        Returns (str): deploy_overrides_file
        """
        return self.deploy_overrides_file.strip()

    def get_deploy_chart_file(self) -> str:
        """
        Getter for the deploy_chart_file

        Returns (str): deploy_chart_file
        """
        return self.deploy_chart_file.strip()

    def get_prestage_images_file(self) -> str:
        """
        Getter for the prestage_images_file

        Returns (str): prestage_images_file
        """
        return self.prestage_images_file.strip()
