from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_remove_with_namespace_keywords import SystemApplicationRemoveWithNamespaceKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.cloud_platform.system.openbao.openbao_keywords import OpenBaoKeywords
from keywords.cloud_platform.system.registry.system_registry_image_list_keywords import SystemRegistryImageListKeywords
from keywords.cloud_platform.system.vault.objects.subcloud_state_observation_object import SubcloudStateObservationObject
from keywords.cloud_platform.system.vault.vault_keywords import VaultKeywords
from keywords.cloud_platform.system.vault.vault_to_openbao_migration_keywords import VaultToOpenBaoMigrationKeywords
from keywords.linux.ls.ls_keywords import LsKeywords


class VaultMigrationSubcloudKeywords(BaseKeyword):
    """Keywords to follow a subcloud from its system controller while Vault is migrated to OpenBao on it."""

    REQUIRED_REGISTRY_IMAGES = (
        "docker.io/hashicorp/vault",
        "docker.io/hashicorp/vault-k8s",
        "docker.io/hashicorp/vault-csi-provider",
        "docker.io/starlingx/stx-vault-manager",
        "quay.io/openbao/openbao",
        "docker.io/starlingx/stx-openbao-manager",
    )

    def __init__(self, system_controller_ssh: SSHConnection, subcloud_ssh: SSHConnection, subcloud_name: str):
        """Initialize the subcloud keywords.

        Args:
            system_controller_ssh (SSHConnection): SSH connection to the active controller of the system controller.
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
            subcloud_name (str): The subcloud name, as the system controller lists it.
        """
        self.system_controller_ssh = system_controller_ssh
        self.subcloud_name = subcloud_name
        self.subclouds = DcManagerSubcloudListKeywords(system_controller_ssh)
        self.registry = SystemRegistryImageListKeywords(system_controller_ssh)
        self.subcloud_alarms = AlarmListKeywords(subcloud_ssh)
        self.observations = SubcloudStateObservationObject()

    def get_missing_registry_images(self) -> list[str]:
        """Get the images Vault and OpenBao need that the system controller registry does not hold.

        A subcloud pulls its application images from the registry of the system controller, so the
        applications must have been applied there once before they can be applied on a subcloud.
        Only the image names are compared, not their tags.

        Returns:
            list[str]: The required image names that are absent from the registry; empty if all are present.
        """
        present = self.registry.get_registry_image_list().get_image_names()
        return [image for image in self.REQUIRED_REGISTRY_IMAGES if image not in present]

    def can_preload_registry_images(self) -> bool:
        """Check that Vault and OpenBao are not deployed on the system controller, so applying them there to fill the registry disturbs nothing.

        Returns:
            bool: True if neither application is deployed on the system controller.
        """
        migration = VaultToOpenBaoMigrationKeywords(self.system_controller_ssh)
        return not migration.is_app_deployed(VaultKeywords.APP_NAME) and not migration.is_app_deployed(OpenBaoKeywords.APP_NAME)

    def preload_registry_images(self) -> None:
        """Apply Vault and then OpenBao on the system controller, then remove both, so the system controller registry holds their images.

        A subcloud pulls the images from that registry, and the registry keeps them after the applications are removed.
        Both applications and their namespaces are removed again, also when applying one of them fails.
        """
        vault = VaultKeywords(self.system_controller_ssh)
        remover = SystemApplicationRemoveWithNamespaceKeywords(self.system_controller_ssh)
        get_logger().log_info("Applying Vault and OpenBao on the system controller to load their images into its registry")
        try:
            vault.deploy_app()
            vault.wait_for_unseal(timeout=900)
            chart = LsKeywords(self.system_controller_ssh).get_first_matching_file(OpenBaoKeywords.CHART_PATH)
            SystemApplicationUploadKeywords(self.system_controller_ssh).upload_app_if_needed(OpenBaoKeywords.APP_NAME, chart)
            SystemApplicationApplyKeywords(self.system_controller_ssh).system_application_apply(OpenBaoKeywords.APP_NAME, timeout=900)
            OpenBaoKeywords(self.system_controller_ssh).wait_for_unseal(timeout=900)
        finally:
            remover.remove_app_and_namespace(OpenBaoKeywords.APP_NAME, OpenBaoKeywords.NAMESPACE)
            vault.remove_app_and_namespace()

    def record_subcloud_state(self) -> None:
        """Read the state of the subcloud from the system controller and record it as one observation."""
        subcloud = self.subclouds.get_dcmanager_subcloud_list().get_subcloud_by_name(self.subcloud_name)
        self.observations.add(subcloud.get_management(), subcloud.get_availability(), subcloud.get_deploy_status(), subcloud.get_sync())

    def get_observations(self) -> SubcloudStateObservationObject:
        """Get the subcloud states recorded so far.

        Returns:
            SubcloudStateObservationObject: The recorded observations.
        """
        return self.observations

    def get_alarm_ids(self) -> list[str]:
        """Get the IDs of the alarms present on the subcloud.

        Returns:
            list[str]: The sorted distinct alarm IDs.
        """
        return sorted({alarm.get_alarm_id() for alarm in self.subcloud_alarms.alarm_list()})

    def get_new_alarm_ids(self, alarm_ids_before: list[str]) -> list[str]:
        """Get the alarms present on the subcloud now that were not present before.

        Args:
            alarm_ids_before (list[str]): The alarm IDs recorded earlier.

        Returns:
            list[str]: The sorted IDs of the alarms that appeared since.
        """
        return [alarm_id for alarm_id in self.get_alarm_ids() if alarm_id not in alarm_ids_before]
