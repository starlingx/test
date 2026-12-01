"""Batch subcloud deployment tests.

Deploys every subcloud defined in the lab config from a single system
controller, then validates each one. Covers plain batch deploy on N / N-1 / N-2,
and batch deploy with external registry route injection for IPv6 labs.

Prerequisites:
    - System controller accessible (--lab_config_file)
    - Subclouds defined in the lab config
    - Deployment assets available (--deployment_assets_config_file)
    - For the registry-routes tests: the system controller has a working NAT64
      route to the external registry

Run with:
    pytest starlingx/testcases/cloud_platform/regression/dc/deployment/test_deploy_batch_subclouds.py \
        --lab_config_file=<LAB_CONFIG> \
        --deployment_assets_config_file=<DEPLOYMENT_ASSETS_CONFIG> -v

Markers:
    - @mark.lab_has_subcloud: requires at least one subcloud in config
    - @mark.subcloud_lab_is_ipv6: registry-routes tests only (NAT64 route needed)
"""

from typing import List

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_lifecycle_keywords import DcManagerSubcloudLifecycleKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_state_watcher_keywords import DEPLOY_IN_PROGRESS_STATES, DcManagerSubcloudStateWatcherKeywords
from keywords.cloud_platform.dcmanager.subcloud_deploy_config_sync_keywords import SubcloudDeployConfigSyncKeywords
from keywords.cloud_platform.dcmanager.subcloud_deploy_with_external_registry_keywords import SubcloudDeployWithExternalRegistryKeywords
from keywords.cloud_platform.dcmanager.subcloud_picker_keywords import SubcloudPickerKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.sync_files.sync_deployment_assets import SyncDeploymentAssets
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager


# --- Setup Helpers ---


def ensure_all_subclouds_undeployed(primary_ssh: SSHConnection, secondary_ssh: SSHConnection, subcloud_names: List[str]) -> None:
    """Ensure all config subclouds are undeployed from both system controllers.

    For each subcloud that exists on either controller, it will be powered off,
    unmanaged, and deleted.

    Args:
        primary_ssh (SSHConnection): SSH connection to the primary system controller.
        secondary_ssh (SSHConnection): SSH connection to the secondary system controller, or None.
        subcloud_names (List[str]): List of subcloud names to ensure are undeployed.
    """
    for subcloud_name in subcloud_names:
        owner_ssh = SubcloudPickerKeywords.find_subcloud_owner(subcloud_name, primary_ssh, secondary_ssh)
        if owner_ssh is not None:
            get_logger().log_info(f"Subcloud '{subcloud_name}' is deployed, removing it")
            DcManagerSubcloudLifecycleKeywords(owner_ssh).delete_subcloud(subcloud_name)
        else:
            get_logger().log_info(f"Subcloud '{subcloud_name}' is not deployed on any system controller")


def inject_registry_into_all_bootstraps(ssh_connection: SSHConnection, subcloud_names: List[str]) -> List[tuple]:
    """Inject the central cloud registry config into every subcloud's bootstrap values.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller.
        subcloud_names (List[str]): Subclouds to update.

    Returns:
        List[tuple]: One (backup_file, original_file) pair per subcloud, for teardown.
    """
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    bootstrap_backups = []

    for subcloud_name in subcloud_names:
        get_logger().log_info(f"Injecting external registry into bootstrap values for subcloud '{subcloud_name}'")
        original_file = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name).get_bootstrap_file()
        backup_file = registry_deploy_kw.inject_registry_into_bootstrap(subcloud_name)
        bootstrap_backups.append((backup_file, original_file))

    return bootstrap_backups


# --- Teardown Helpers ---


def cleanup_all_subcloud_bootstraps(ssh_connection: SSHConnection, bootstrap_backups: List[tuple]) -> None:
    """Restore bootstrap values for every subcloud that was modified.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller.
        bootstrap_backups (List[tuple]): (backup_file, original_file) pairs to restore.
    """
    get_logger().log_teardown_step("Restore bootstrap values for all subclouds")
    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(ssh_connection)
    for backup_file, original_file in bootstrap_backups:
        registry_deploy_kw.restore_bootstrap_values(backup_file, original_file)


# --- Test Cases ---


@mark.p0
@mark.lab_has_subcloud
def test_deploy_subclouds_in_batch_n_release():
    """Deploy all config subclouds on N release and validate health.

    Deploys all subclouds defined in the lab config on the primary system
    controller. Existing subclouds are removed first regardless of which
    system controller owns them.

    Preconditions:
        - System controller is accessible
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets to standby controller
        - Remove all config subclouds from both system controllers

    Test Steps:
        1. Deploy all config subclouds using dcmanager subcloud add
        2. Wait for all subclouds to reach deploy complete
        3. Wait for all subclouds to come online
        4. Manage all subclouds
        5. Validate sync status is in-sync for each subcloud
        6. Validate cluster health on each subcloud

    Teardown:
        - None
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    # Deploy all subclouds (fire all without waiting)
    get_logger().log_test_case_step("Deploy all config subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Triggering deploy for subcloud '{subcloud_name}'")
        DcManagerSubcloudAddKeywords(primary_ssh).dcmanager_subcloud_add(subcloud_name, wait_for_status=False)

    # Watch all subclouds reach deploy complete
    get_logger().log_test_case_step("Wait for all subclouds to reach deploy complete")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="deploy_status",
        in_progress_states=DEPLOY_IN_PROGRESS_STATES,
        complete_state="complete",
    )

    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    # Validate sync status for all subclouds
    get_logger().log_test_case_step("Validate sync status for all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating sync status for subcloud '{subcloud_name}'")
        dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    # Validate health on each subcloud
    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p0
@mark.lab_has_subcloud
def test_deploy_subclouds_in_batch_n_minus_1_release(request: FixtureRequest):
    """Deploy all config subclouds on N-1 release and validate health.

    Deploys all subclouds defined in the lab config on the primary system
    controller using the N-1 release. Existing subclouds are removed first
    regardless of which system controller owns them.

    Preconditions:
        - System controller is accessible
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets to standby controller
        - Remove all config subclouds from both system controllers
        - Sync N-1 release configs into default paths (if release folder exists)

    Test Steps:
        1. Deploy all config subclouds using dcmanager subcloud add with --release N-1
        2. Wait for all subclouds to reach deploy complete
        3. Wait for all subclouds to come online
        4. Manage all subclouds
        5. Validate cluster health on each subcloud

    Teardown:
        - Restore N-release configs to default paths
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()
    n_minus_1_release = str(CloudPlatformVersionManager.get_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    get_logger().log_setup_step(f"Sync N-1 ({n_minus_1_release}) configs for all subclouds")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(primary_ssh)
    swapped_subclouds = config_sync_kw.sync_all_subclouds_configs_for_release(config_subcloud_names, n_minus_1_release, n_release_version)

    if swapped_subclouds:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step("Restore N-release configs to default paths"),
                config_sync_kw.restore_all_subclouds_n_release_configs(swapped_subclouds, n_release_version),
            )
        )

    # Deploy all subclouds with N-1 release (fire all without waiting)
    get_logger().log_test_case_step(f"Deploy all config subclouds with release {n_minus_1_release}")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Triggering deploy for subcloud '{subcloud_name}' with release {n_minus_1_release}")
        DcManagerSubcloudAddKeywords(primary_ssh).dcmanager_subcloud_add(subcloud_name, release_id=n_minus_1_release, wait_for_status=False)

    # Watch all subclouds reach deploy complete
    get_logger().log_test_case_step("Wait for all subclouds to reach deploy complete")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="deploy_status",
        in_progress_states=DEPLOY_IN_PROGRESS_STATES,
        complete_state="complete",
    )

    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    # Validate health on each subcloud (no sync check for N-1)
    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p0
@mark.lab_has_subcloud
def test_deploy_subclouds_in_batch_n_minus_2_release(request: FixtureRequest):
    """Deploy all config subclouds on N-2 release and validate health.

    Deploys all subclouds defined in the lab config on the primary system
    controller using the N-2 release. Existing subclouds are removed first
    regardless of which system controller owns them.

    Preconditions:
        - System controller is accessible
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets to standby controller
        - Remove all config subclouds from both system controllers
        - Sync N-2 release configs into default paths (if release folder exists)

    Test Steps:
        1. Deploy all config subclouds using dcmanager subcloud add with --release N-2
        2. Wait for all subclouds to reach deploy complete
        3. Wait for all subclouds to come online
        4. Manage all subclouds
        5. Validate cluster health on each subcloud

    Teardown:
        - Restore N-release configs to default paths
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()
    n_minus_2_release = str(CloudPlatformVersionManager.get_second_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    get_logger().log_setup_step(f"Sync N-2 ({n_minus_2_release}) configs for all subclouds")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(primary_ssh)
    swapped_subclouds = config_sync_kw.sync_all_subclouds_configs_for_release(config_subcloud_names, n_minus_2_release, n_release_version)

    if swapped_subclouds:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step("Restore N-release configs to default paths"),
                config_sync_kw.restore_all_subclouds_n_release_configs(swapped_subclouds, n_release_version),
            )
        )

    # Deploy all subclouds with N-2 release (fire all without waiting)
    get_logger().log_test_case_step(f"Deploy all config subclouds with release {n_minus_2_release}")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Triggering deploy for subcloud '{subcloud_name}' with release {n_minus_2_release}")
        DcManagerSubcloudAddKeywords(primary_ssh).dcmanager_subcloud_add(subcloud_name, release_id=n_minus_2_release, wait_for_status=False)

    # Watch all subclouds reach deploy complete
    get_logger().log_test_case_step("Wait for all subclouds to reach deploy complete")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="deploy_status",
        in_progress_states=DEPLOY_IN_PROGRESS_STATES,
        complete_state="complete",
    )

    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    # Validate health on each subcloud (no sync check for N-2)
    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()


# --- Batch Deploy With External Registry Routes ---


@mark.p1
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_subclouds_in_batch_n_release_with_registry_routes(request: FixtureRequest):
    """Deploy all config subclouds on N release with external registry route injection.

    Deploys every subcloud in the lab config from the central cloud, which owns
    all subclouds. Each subcloud is deployed with phased deploy so a NAT64 route
    to the external registry can be injected between its install and bootstrap
    phases, letting bootstrap pull images from the external registry.

    Unlike the plain batch tests, subclouds are deployed one after another rather
    than fired in parallel: the route injection has to land between install and
    bootstrap for each subcloud individually.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to the external registry
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets
        - Remove all config subclouds from both system controllers
        - Backup and inject external registry into every subcloud's bootstrap values

    Test Steps:
        1. Deploy each config subcloud with phased deploy and registry route injection
        2. Wait for all subclouds to come online
        3. Manage all subclouds
        4. Validate sync status is in-sync for each subcloud
        5. Validate cluster health on each subcloud

    Teardown:
        - Restore original bootstrap values for all subclouds
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    get_logger().log_setup_step("Backup and inject external registry into all subcloud bootstrap values")
    bootstrap_backups = inject_registry_into_all_bootstraps(primary_ssh, config_subcloud_names)

    request.addfinalizer(lambda: cleanup_all_subcloud_bootstraps(primary_ssh, bootstrap_backups))

    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step("Deploy all config subclouds with registry route injection")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Deploying subcloud '{subcloud_name}' with registry route injection")
        registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step("Validate sync status for all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating sync status for subcloud '{subcloud_name}'")
        dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_subclouds_in_batch_n_minus_1_release_with_registry_routes(request: FixtureRequest):
    """Deploy all config subclouds on N-1 release with external registry route injection.

    Same flow as the N-release variant, targeting the N-1 release. Subcloud
    deploy configs are swapped to their N-1 equivalents during setup and
    restored in teardown.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to the external registry
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets
        - Remove all config subclouds from both system controllers
        - Sync N-1 release configs into default paths (if release folder exists)
        - Backup and inject external registry into every subcloud's bootstrap values

    Test Steps:
        1. Deploy each config subcloud on N-1 with phased deploy and registry route injection
        2. Wait for all subclouds to come online
        3. Manage all subclouds
        4. Validate cluster health on each subcloud

    Teardown:
        - Restore original bootstrap values for all subclouds
        - Restore N-release configs to default paths
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()
    n_minus_1_release = str(CloudPlatformVersionManager.get_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    get_logger().log_setup_step(f"Sync N-1 ({n_minus_1_release}) configs for all subclouds")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(primary_ssh)
    swapped_subclouds = config_sync_kw.sync_all_subclouds_configs_for_release(config_subcloud_names, n_minus_1_release, n_release_version)

    if swapped_subclouds:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step("Restore N-release configs to default paths"),
                config_sync_kw.restore_all_subclouds_n_release_configs(swapped_subclouds, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into all subcloud bootstrap values")
    bootstrap_backups = inject_registry_into_all_bootstraps(primary_ssh, config_subcloud_names)

    request.addfinalizer(lambda: cleanup_all_subcloud_bootstraps(primary_ssh, bootstrap_backups))

    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Deploy all config subclouds on release {n_minus_1_release} with registry route injection")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Deploying subcloud '{subcloud_name}' on release {n_minus_1_release} with registry route injection")
        registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_1_release)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    # No sync check for N-1 - subclouds on an older release are expected out-of-sync
    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_ipv6
def test_deploy_subclouds_in_batch_n_minus_2_release_with_registry_routes(request: FixtureRequest):
    """Deploy all config subclouds on N-2 release with external registry route injection.

    Same flow as the N-release variant, targeting the N-2 release. Subcloud
    deploy configs are swapped to their N-2 equivalents during setup and
    restored in teardown.

    Preconditions:
        - System controller is accessible
        - System controller has a working NAT64 route to the external registry
        - Subclouds are defined in the lab config

    Setup:
        - Sync deployment assets
        - Remove all config subclouds from both system controllers
        - Sync N-2 release configs into default paths (if release folder exists)
        - Backup and inject external registry into every subcloud's bootstrap values

    Test Steps:
        1. Deploy each config subcloud on N-2 with phased deploy and registry route injection
        2. Wait for all subclouds to come online
        3. Manage all subclouds
        4. Validate cluster health on each subcloud

    Teardown:
        - Restore original bootstrap values for all subclouds
        - Restore N-release configs to default paths
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    lab_config = ConfigurationManager.get_lab_config()
    secondary_config = lab_config.get_secondary_system_controller_config()
    secondary_ssh = LabConnectionKeywords().get_secondary_active_controller_ssh() if secondary_config is not None else None

    config_subcloud_names = lab_config.get_subcloud_names()
    n_minus_2_release = str(CloudPlatformVersionManager.get_second_last_major_release())
    n_release_version = str(CloudPlatformVersionManager.get_sw_version())

    get_logger().log_setup_step("Sync deployment assets")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Ensure all config subclouds are undeployed")
    ensure_all_subclouds_undeployed(primary_ssh, secondary_ssh, config_subcloud_names)

    get_logger().log_setup_step(f"Sync N-2 ({n_minus_2_release}) configs for all subclouds")
    config_sync_kw = SubcloudDeployConfigSyncKeywords(primary_ssh)
    swapped_subclouds = config_sync_kw.sync_all_subclouds_configs_for_release(config_subcloud_names, n_minus_2_release, n_release_version)

    if swapped_subclouds:
        request.addfinalizer(
            lambda: (
                get_logger().log_teardown_step("Restore N-release configs to default paths"),
                config_sync_kw.restore_all_subclouds_n_release_configs(swapped_subclouds, n_release_version),
            )
        )

    get_logger().log_setup_step("Backup and inject external registry into all subcloud bootstrap values")
    bootstrap_backups = inject_registry_into_all_bootstraps(primary_ssh, config_subcloud_names)

    request.addfinalizer(lambda: cleanup_all_subcloud_bootstraps(primary_ssh, bootstrap_backups))

    registry_deploy_kw = SubcloudDeployWithExternalRegistryKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Deploy all config subclouds on release {n_minus_2_release} with registry route injection")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Deploying subcloud '{subcloud_name}' on release {n_minus_2_release} with registry route injection")
        registry_deploy_kw.deploy_subcloud_phased_with_registry_routes(subcloud_name, release_id=n_minus_2_release)

    get_logger().log_test_case_step("Wait for all subclouds to come online")
    DcManagerSubcloudStateWatcherKeywords(primary_ssh).watch_subclouds(
        subcloud_names=config_subcloud_names,
        field_to_watch="availability",
        in_progress_states=["offline"],
        complete_state="online",
    )

    get_logger().log_test_case_step("Manage all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Managing subcloud '{subcloud_name}'")
        dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    # No sync check for N-2 - subclouds on an older release are expected out-of-sync
    get_logger().log_test_case_step("Validate cluster health on all subclouds")
    for subcloud_name in config_subcloud_names:
        get_logger().log_info(f"Validating health on subcloud '{subcloud_name}'")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        HealthKeywords(subcloud_ssh).validate_healty_cluster()
