from config.deployment_assets.objects.deployment_assets import DeploymentAssets
from config.deployment_assets.objects.deployment_assets_config import DeploymentAssetsConfig
from framework.resources.resource_finder import get_stx_resource_path


def _load_migration_config() -> DeploymentAssetsConfig:
    """Load the deployment assets config used by the SX to DX migration unit tests.

    Returns:
        DeploymentAssetsConfig: The loaded config.
    """
    config_file = get_stx_resource_path("unit_tests/config/deployment_assets/sx_to_dx_migration_deployment_assets_config.json5")
    return DeploymentAssetsConfig(config_file)


def test_migration_values_are_loaded():
    """Tests that the playbook overrides are loaded."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud1")

    overrides = assets.get_sx_to_dx_migration_overrides()
    assert overrides["external_oam_node_0_address"] == "10.10.10.13"
    assert overrides["management_addrpool_name"] == "management-ipv4"
    assert overrides["admin_node_1_address"] == "192.168.210.4"
    assert assets.get_missing_sx_to_dx_migration_keys() == []


def test_standard_files_are_the_only_files_of_the_subcloud():
    """Tests that the AIO-SX files are not settings: they are generated, and the standard files stay as configured."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud1")

    assert assets.get_bootstrap_file() == "/home/sysadmin/bootstrap-values-subcloud1.yml"
    assert assets.get_deployment_config_file() == "/home/sysadmin/deployment-config-subcloud1.yaml"
    assert assets.get_install_file() == "/home/sysadmin/install-values-subcloud1.yml"
    for removed_getter in ("get_simplex_bootstrap_file", "get_simplex_deployment_config_file", "get_simplex_install_file", "get_duplex_deployment_config_file"):
        assert not hasattr(assets, removed_getter)


def test_rook_ceph_floating_monitor_size():
    """Tests that the optional floating monitor size is loaded as a number, and is None when not configured."""
    config = _load_migration_config()

    assert config.get_subcloud_deployment_assets("subcloud1").get_rook_ceph_floating_monitor_size() == 20
    assert config.get_subcloud_deployment_assets("subcloud5").get_rook_ceph_floating_monitor_size() is None


def test_overrides_getter_returns_a_copy():
    """Tests that changing the returned overrides does not change the loaded config."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud1")

    assets.get_sx_to_dx_migration_overrides()["external_oam_node_0_address"] = "changed"

    assert assets.get_sx_to_dx_migration_overrides()["external_oam_node_0_address"] == "10.10.10.13"


def test_migration_not_configured_when_some_overrides_are_missing():
    """Tests that a subcloud without some of the playbook overrides names each missing key."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud2")

    assert assets.get_missing_sx_to_dx_migration_keys() == [
        "sx_to_dx_migration_overrides.pxeboot_node_0_address",
        "sx_to_dx_migration_overrides.pxeboot_node_1_address",
        "sx_to_dx_migration_overrides.pxeboot_addrpool_name",
    ]


def test_migration_not_configured_when_overrides_are_missing():
    """Tests that a subcloud without the playbook overrides names every missing key."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud3")

    assert assets.get_sx_to_dx_migration_overrides() == {}
    missing = assets.get_missing_sx_to_dx_migration_keys()
    assert len(missing) == len(DeploymentAssets.SX_TO_DX_REQUIRED_OVERRIDES)
    assert "sx_to_dx_migration_overrides.pxeboot_addrpool_name" in missing


def test_migration_not_configured_when_values_are_blank_or_partial():
    """Tests that blank values and missing keys are both reported."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud4")

    missing = assets.get_missing_sx_to_dx_migration_keys()
    assert "sx_to_dx_migration_overrides.external_oam_node_1_address" in missing
    assert "sx_to_dx_migration_overrides.external_oam_addrpool_name" in missing
    assert "sx_to_dx_migration_overrides.external_oam_node_0_address" not in missing


def test_existing_subcloud_without_migration_keys_still_loads():
    """Tests that subclouds without any migration key keep working as before."""
    assets = _load_migration_config().get_subcloud_deployment_assets("subcloud5")

    assert assets.get_deployment_config_file() == "/home/sysadmin/deployment-config-subcloud5.yaml"
    assert assets.get_sx_to_dx_migration_overrides() == {}
