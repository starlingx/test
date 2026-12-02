"""Subcloud deployment with external registry route injection.

Deploys subclouds using phased deployment (create, install, bootstrap, config)
with NAT64 route injection between install and bootstrap phases. This enables
subclouds on IPv6 networks to pull container images from an external registry
during bootstrap.

The test configures the subcloud's bootstrap values with the system controller's
docker_registries config, injects the NAT64 route after install-complete, and
restores the original bootstrap values in teardown.

Prerequisites:
    - System controller is accessible (--lab_config_file)
    - System controller has a working NAT64 route to the external registry
    - Deployment assets synced to system controller

Run with:
    pytest starlingx/testcases/cloud_platform/regression/dc/deployment/test_deploy_subcloud_external_registry.py \
        --lab_config_file=<LAB_CONFIG> \
        --deployment_assets_config_file=<DEPLOYMENT_ASSETS_CONFIG> -v -s

Markers:
    - @mark.lab_has_subcloud: Requires at least one subcloud in config
    - @mark.subcloud_lab_is_ipv6: Only runs on IPv6 labs (NAT64 route needed)
"""

from pytest import mark
from pytest import FixtureRequest

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_lifecycle_keywords import DcManagerSubcloudLifecycleKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.subcloud_deploy_config_sync_keywords import SubcloudDeployConfigSyncKeywords
from keywords.cloud_platform.dcmanager.subcloud_deploy_with_external_registry_keywords import SubcloudDeployWithExternalRegistryKeywords
from keywords.cloud_platform.dcmanager.subcloud_deployment_assets_keywords import SubcloudDeploymentAssetsKeywords
from keywords.cloud_platform.dcmanager.subcloud_picker_keywords import SubcloudPickerKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.sync_files.sync_deployment_assets import SyncDeploymentAssets
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager


# --- Setup Helpers ---


def get_undeployed_subcloud_name() -> str:
    """Get an undeployed subcloud name, checking both system controllers.

    Returns:
        str: Subcloud name ready for deployment.
    """
    subcloud_name = SubcloudPickerKeywords.pick_undeployed_with_fallback()
    if subcloud_name is not None:
        return subcloud_name

    get_logger().log_info("All config subclouds are deployed, removing one to free it")
    owner_ssh, result = SubcloudPickerKeywords.pick_with_fallback(present_in_config=True)
    subcloud_name = result.get_name()
    # Fail before removing the subcloud if it cannot be deployed again.
    SubcloudDeploymentAssetsKeywords(LabConnectionKeywords().get_active_controller_ssh()).validate_subcloud_deployment_assets(subcloud_name)
    DcManagerSubcloudLifecycleKeywords(owner_ssh).delete_subcloud(subcloud_name)
    return subcloud_name


# --- Teardown Helpers ---


def cleanup_subcloud_bootstrap(ssh_connection: SSHConnection, backup_file: str, original_file: str) -> None:
    """Restore subcloud bootstrap values from backup.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller.
        backup_file (str): Path to the backup file.
        original_file (str): Original bootstrap file path.
    """
    get_logger().log_teardown_step("Restore subcloud bootstrap values")
    SubcloudDeployWithExternalRegistryKeywords(ssh_connection).restore_bootstrap_values(backup_file, original_file)


def manage_subcloud(ssh_connection: SSHConnection, subcloud_name: str) -> None:
    """Wait for subcloud to come online and manage it.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller.
        subcloud_name (str): Subcloud to manage.
    """
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(ssh_connection)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to come online")
    dcm_sc_list_kw.validate_subcloud_availability_status(subcloud_name)

    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    DcManagerSubcloudManagerKeywords(ssh_connection).get_dcmanager_subcloud_manage(subcloud_name, timeout=60)


# --- Test Cases ---


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_release_with_registry_routes(request: FixtureRequest):
    """Deploy a single subcloud on N release with external registry route injection.

    Performs phased subcloud deployment with NAT64 route injection between
    install and bootstrap. Configures the subcloud's bootstrap values with
    the external registry from the system controller, then deploys.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore original subcloud bootstrap values
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_minus_1_release_with_registry_routes(request: FixtureRequest):
    """Deploy a single subcloud on N-1 release with external registry route injection.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Sync N-1 release configs into default path (if release folder exists)
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore N-release configs to default path
        - Restore original subcloud bootstrap values
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    n_minus_1_release = str(CloudPlatformVersionManager.get_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())
    get_logger().log_info(f"Target release: {n_minus_1_release}")

    get_logger().log_setup_step(f"Sync N-1 ({n_minus_1_release}) configs for '{subcloud_name}'")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(ssh_connection)
    configs_swapped = config_sync_kw.sync_subcloud_configs_for_release(subcloud_name, n_minus_1_release, n_release_version)

    if configs_swapped:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step(f"Restore N-release configs for '{subcloud_name}'"),
                config_sync_kw.restore_n_release_configs(subcloud_name, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_1_release)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_minus_2_release_with_registry_routes(request: FixtureRequest):
    """Deploy a single subcloud on N-2 release with external registry route injection.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Sync N-2 release configs into default path (if release folder exists)
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore N-release configs to default path
        - Restore original subcloud bootstrap values
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    n_minus_2_release = str(CloudPlatformVersionManager.get_second_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())
    get_logger().log_info(f"Target release: {n_minus_2_release}")

    get_logger().log_setup_step(f"Sync N-2 ({n_minus_2_release}) configs for '{subcloud_name}'")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(ssh_connection)
    configs_swapped = config_sync_kw.sync_subcloud_configs_for_release(subcloud_name, n_minus_2_release, n_release_version)

    if configs_swapped:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step(f"Restore N-release configs for '{subcloud_name}'"),
                config_sync_kw.restore_n_release_configs(subcloud_name, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_2_release)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


# --- Deploy From System Controller 1 ---


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_release_with_registry_routes_from_system_controller_1(request: FixtureRequest):
    """Deploy a single subcloud on N release with external registry route injection, driven from controller-1.

    Performs phased subcloud deployment with NAT64 route injection between
    install and bootstrap. Configures the subcloud's bootstrap values with
    the external registry from the system controller, then deploys.

    Preconditions:
        - System controller is a duplex with an available standby controller
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Swact the system controller so controller-1 is active
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore original subcloud bootstrap values
        - Swact the system controller back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(
        lambda: (
            get_logger().log_teardown_step("Swact the system controller back to controller-0"),
            SystemHostSwactKeywords(LabConnectionKeywords().get_active_controller_ssh()).ensure_controller_is_active("controller-0"),
        )
    )
    get_logger().log_setup_step("Make controller-1 the active system controller")
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_minus_1_release_with_registry_routes_from_system_controller_1(request: FixtureRequest):
    """Deploy a single subcloud on N-1 release with external registry route injection, driven from controller-1.

    Preconditions:
        - System controller is a duplex with an available standby controller
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Swact the system controller so controller-1 is active
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Sync N-1 release configs into default path (if release folder exists)
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore original subcloud bootstrap values
        - Restore N-release configs to default path
        - Swact the system controller back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(
        lambda: (
            get_logger().log_teardown_step("Swact the system controller back to controller-0"),
            SystemHostSwactKeywords(LabConnectionKeywords().get_active_controller_ssh()).ensure_controller_is_active("controller-0"),
        )
    )
    get_logger().log_setup_step("Make controller-1 the active system controller")
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    n_minus_1_release = str(CloudPlatformVersionManager.get_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())
    get_logger().log_info(f"Target release: {n_minus_1_release}")

    get_logger().log_setup_step(f"Sync N-1 ({n_minus_1_release}) configs for '{subcloud_name}'")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(ssh_connection)
    configs_swapped = config_sync_kw.sync_subcloud_configs_for_release(subcloud_name, n_minus_1_release, n_release_version)

    if configs_swapped:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step(f"Restore N-release configs for '{subcloud_name}'"),
                config_sync_kw.restore_n_release_configs(subcloud_name, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_1_release)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_single_subcloud_n_minus_2_release_with_registry_routes_from_system_controller_1(request: FixtureRequest):
    """Deploy a single subcloud on N-2 release with external registry route injection, driven from controller-1.

    Preconditions:
        - System controller is a duplex with an available standby controller
        - System controller has a working NAT64 route to external registry
        - At least one subcloud is defined in the lab config

    Setup:
        - Swact the system controller so controller-1 is active
        - Sync deployment assets
        - Find or free an undeployed subcloud
        - Sync N-2 release configs into default path (if release folder exists)
        - Backup and inject external registry into subcloud bootstrap values

    Test Steps:
        1. Create subcloud via dcmanager subcloud deploy create
        2. Install subcloud via dcmanager subcloud deploy install
        3. SSH to subcloud and add NAT64 route to external registry
        4. Verify connectivity to external registry
        5. Bootstrap subcloud via dcmanager subcloud deploy bootstrap
        6. Configure subcloud via dcmanager subcloud deploy config
        7. Manage subcloud
        8. Validate subcloud health

    Teardown:
        - Restore original subcloud bootstrap values
        - Restore N-release configs to default path
        - Swact the system controller back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(
        lambda: (
            get_logger().log_teardown_step("Swact the system controller back to controller-0"),
            SystemHostSwactKeywords(LabConnectionKeywords().get_active_controller_ssh()).ensure_controller_is_active("controller-0"),
        )
    )
    get_logger().log_setup_step("Make controller-1 the active system controller")
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(ssh_connection).sync_assets()

    get_logger().log_setup_step("Find or free an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()

    n_minus_2_release = str(CloudPlatformVersionManager.get_second_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())
    get_logger().log_info(f"Target release: {n_minus_2_release}")

    get_logger().log_setup_step(f"Sync N-2 ({n_minus_2_release}) configs for '{subcloud_name}'")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(ssh_connection)
    configs_swapped = config_sync_kw.sync_subcloud_configs_for_release(subcloud_name, n_minus_2_release, n_release_version)

    if configs_swapped:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step(f"Restore N-release configs for '{subcloud_name}'"),
                config_sync_kw.restore_n_release_configs(subcloud_name, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into subcloud bootstrap values")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    subcloud_bootstrap_file = sc_assets.get_bootstrap_file()
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)

    request.addfinalizer(lambda: cleanup_subcloud_bootstrap(ssh_connection, backup_file, subcloud_bootstrap_file))

    registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_2_release)
    manage_subcloud(ssh_connection, subcloud_name)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_controller0_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()
