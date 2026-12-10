"""Migration of an AIO-SX subcloud to AIO-DX.

The subcloud is deployed as AIO-SX, migrated with the 'migrate_sx_to_dx.yml' playbook, and its second
controller is installed with 'dcmanager subcloud deploy config'. The migration is one-way, so the
subcloud stays AIO-DX afterwards. The next run deletes and redeploys it as AIO-SX.

The subcloud must be declared Duplex in the lab config with both controllers, so the second server exists
and the power keywords know every controller. Its standard bootstrap values, install values and deployment
config describe an AIO-DX deployment. The test generates the AIO-SX versions of them, and the deployment
config that only adds controller-1, from those files at run time. The generated files are owner-only files on
the system controller and are removed after use. The standard files are not changed.

Lab configuration (deployment_assets.json5, per subcloud):
    - sx_to_dx_migration_overrides: node addresses and address pool names for the playbook.
    - rook_ceph_floating_monitor_size: only when the subcloud uses Rook-Ceph.

Markers:
    - @mark.subcloud_lab_is_duplex: the lab has a duplex subcloud capacity (controller-1 is available).
"""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from keywords.cloud_platform.dcmanager.subcloud_sx_to_dx_migration_keywords import SubcloudSxToDxMigrationKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.sync_files.sync_deployment_assets import SyncDeploymentAssets
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords


@mark.p2
@mark.subcloud_lab_is_duplex
def test_migrate_sx_to_dx_subcloud(request: FixtureRequest):
    """Migrate an AIO-SX subcloud to AIO-DX and validate it as a duplex subcloud.

    Preconditions:
        - System controller is accessible.
        - A lab subcloud has the migration settings in deployment_assets.json5 and AIO-DX standard files (see module docstring).
        - Neither the management nor the cluster-host network of the subcloud is on the loopback interface.
        - For a Ceph or Rook-Ceph subcloud, the standard deployment config describes the OSDs (and the monitor) of controller-1.

    Setup:
        - Sync deployment assets to the standby controller.
        - Select the subcloud configured for the migration.

    Test Steps:
        1. Generate the AIO-SX files from the AIO-DX ones and deploy the subcloud as AIO-SX (an existing one is deleted first),
           manage it and wait until in-sync.
        2. Migrate the subcloud to AIO-DX and validate it (migrate_to_duplex keyword): AIO-SX and healthy,
           no network on the loopback interface, replication 2 on Ceph and Rook-Ceph backends, the
           migrate_sx_to_dx.yml playbook, controller-1 install with 'dcmanager subcloud deploy config',
           AIO-DX mode, both controllers unlocked/enabled/available, online/managed/in-sync and healthy.
        3. Lock, reboot and unlock controller-1, then validate both controllers are operational again.
        4. Validate the subcloud is online, managed and in-sync, and the cluster is healthy.

    Teardown:
        - Unlock controller-1 if a failure left it locked.
        - The migration is one-way, so the subcloud stays AIO-DX.
    """
    get_logger().log_setup_step("Sync deployment assets")
    system_controller_ssh = LabConnectionKeywords().get_active_controller_ssh()
    SyncDeploymentAssets(system_controller_ssh).sync_assets()

    migration_keywords = SubcloudSxToDxMigrationKeywords(system_controller_ssh)
    subcloud_name = migration_keywords.get_migration_subcloud_name()
    get_logger().log_setup_step(f"Subcloud '{subcloud_name}' is configured for the SX to DX migration")

    get_logger().log_test_case_step(f"Deploy subcloud '{subcloud_name}' as AIO-SX")
    migration_keywords.deploy_simplex_subcloud(subcloud_name)

    get_logger().log_test_case_step(f"Migrate subcloud '{subcloud_name}' to AIO-DX and validate it")
    migration_keywords.migrate_to_duplex(subcloud_name)
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)

    get_logger().log_test_case_step("Lock, reboot and unlock controller-1")
    lock_keywords = SystemHostLockKeywords(subcloud_ssh)
    request.addfinalizer(lambda: (get_logger().log_teardown_step("Unlock controller-1 if it is locked"), lock_keywords.ensure_host_unlocked("controller-1")))
    lock_keywords.lock_host("controller-1")
    SystemHostRebootKeywords(subcloud_ssh).host_reboot("controller-1")
    lock_keywords.unlock_host("controller-1")
    migration_keywords.validate_controllers_operational(subcloud_ssh)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' is online, managed and in-sync after the controller-1 lock, reboot and unlock")
    migration_keywords.validate_subcloud_online_managed_in_sync(subcloud_name)
    migration_keywords.validate_subcloud_healthy(subcloud_ssh)
