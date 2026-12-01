"""DC Subcloud Backup Restore - Single Subcloud tests.

Verifies restore of a single subcloud backup from central and local storage,
across simplex and duplex topologies and active/N-1/N-2 loads. Covers install
and no-install restores, restore-values overrides, auto-restore, factory-restore,
local restores with registry images, and restores executed from the standby
system controller. Duplex subclouds are powered off automatically by the restore
keyword before an install-based restore.
Each restore is followed by a manage and a subcloud cluster health check.

Prerequisites:
    - System controller accessible (--lab_config_file)
    - A backup must already exist for the target subcloud (produced by the
      corresponding backup-create tests). The registry images restore tests
      need a local backup created with registry images
    - At least one managed, online subcloud matching the target release/topology

Run with:
    pytest starlingx/testcases/cloud_platform/regression/dc/backup_restore/test_backup_restore_single_subcloud.py \
        --lab_config_file=<LAB_CONFIG> -v

Markers:
    - @mark.subcloud_lab_is_simplex / _is_duplex: topology gating
    - @mark.lab_has_subcloud: requires at least one subcloud
"""

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_backup_keywords import DcManagerSubcloudBackupKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_show_keywords import DcManagerSubcloudShowKeywords
from keywords.cloud_platform.dcmanager.objects.dcmanger_subcloud_list_availability_enum import DcManagerSubcloudListAvailabilityEnum
from keywords.cloud_platform.dcmanager.subcloud_factory_ready_keywords import SubcloudFactoryReadyKeywords
from keywords.cloud_platform.dcmanager.subcloud_picker_keywords import SubcloudPickerKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.kpi.dc_kpi_recorder_keywords import DcKpiRecorderKeywords
from keywords.cloud_platform.kpi.dcmanager_log_kpi_keywords import FACTORY_RESTORE_PHASES, FACTORY_RESTORE_SCRIPT_RUNS, FACTORY_RESTORE_SESSION_MARKER, DcManagerLogKpiKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager
from keywords.files.file_keywords import FileKeywords
from pytest import mark

from config.lab.objects.lab_type_enum import LabTypeEnum

# --- Post-Restore Helpers ---


def manage_and_validate_health(system_controller_ssh: SSHConnection, subcloud_name: str) -> None:
    """Manage a restored subcloud and validate its cluster health.

    A restore leaves the subcloud unmanaged. Manage it, then validate the
    subcloud cluster is healthy, mirroring the subcloud deploy flow.

    Args:
        system_controller_ssh (SSHConnection): SSH connection to the active system controller.
        subcloud_name (str): Subcloud that was restored.
    """
    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    DcManagerSubcloudManagerKeywords(system_controller_ssh).get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


# --- Central Restore - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def record_factory_restore_kpis(system_controller_ssh: SSHConnection, subcloud_name: str) -> None:
    """Mine per-phase factory-restore durations from the subcloud and record them.

    The factory restore timeline is written to the subcloud's own
    /var/log/auto-restore.log. After a factory restore the subcloud is at factory
    baseline, so the log is read over the factory SSH connection (factory IP and
    factory credentials). The script runs twice across a reboot and the log can
    carry earlier restores, so mining is anchored at this restore's first run.
    Phases whose markers are not found are skipped, and nothing is recorded when
    the run has no KPI session or database.

    Args:
        system_controller_ssh (SSHConnection): SSH to the system controller (for the
            subcloud software version KPI tag).
        subcloud_name (str): Subcloud that was factory-restored.
    """
    system_controller_version = CloudPlatformVersionManager.get_sw_version().get_name()
    subcloud_version = DcManagerSubcloudShowKeywords(system_controller_ssh).get_dcmanager_subcloud_show(subcloud_name).get_dcmanager_subcloud_show_object().get_software_version()

    subcloud_ssh = LabConnectionKeywords().get_subcloud_factory_ssh(subcloud_name)
    log_kpi = DcManagerLogKpiKeywords(subcloud_ssh)
    since_line = log_kpi.anchor_since_last_session("autorestore", FACTORY_RESTORE_SESSION_MARKER, runs_per_operation=FACTORY_RESTORE_SCRIPT_RUNS)
    durations = log_kpi.mine_phase_durations(subcloud_name, FACTORY_RESTORE_PHASES, since_line=since_line, subcloud_ssh=subcloud_ssh)
    DcKpiRecorderKeywords().record_phase_durations(
        durations,
        kpi_category="Backup_Restore",
        kpi_group="dcmanager_factory_restore",
        name_prefix="dcmanager-factory-restore",
        subcloud_version=subcloud_version,
        system_controller_version=system_controller_version,
        extra_details={"variant": "factory"},
    )


def test_backup_restore_central_single_simplex_subcloud_n_release(request):
    """Restore a simplex subcloud from its central backup running N release.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_release(request):
    """Restore a simplex subcloud from its local backup running N release.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_1_release(request):
    """Restore a simplex subcloud from its central backup running N-1 release.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_2_release(request):
    """Restore a simplex subcloud from its central backup running N-2 release.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_1_release(request):
    """Restore a simplex subcloud from its local backup running N-1 release.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_2_release(request):
    """Restore a simplex subcloud from its local backup running N-2 release.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Central/Local Restore With Restore Values - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_release_with_restore_values(request):
    """Restore a simplex subcloud from its central backup using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its central backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_release_with_restore_values(request):
    """Restore a simplex subcloud from its local backup using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its local backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_1_release_with_restore_values(request):
    """Restore a simplex subcloud from its central backup running N-1 release using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its central backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_2_release_with_restore_values(request):
    """Restore a simplex subcloud from its central backup running N-2 release using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its central backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_1_release_with_restore_values(request):
    """Restore a simplex subcloud from its local backup running N-1 release using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its local backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_2_release_with_restore_values(request):
    """Restore a simplex subcloud from its local backup running N-2 release using restore values.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Create a restore-values yaml on the system controller
        3. Restore the subcloud from its local backup passing the restore-values yaml and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    FileKeywords(system_controller_ssh).create_file_with_echo("restore_values.yaml", 'wipe_ceph_osds: "false"')
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, override_values="restore_values.yaml")
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Local Restore With Registry Images - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_release_with_registry_images(request):
    """Restore a simplex subcloud running N release from a local backup with registry images.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_1_release_with_registry_images(request):
    """Restore a simplex subcloud running N-1 release from a local backup with registry images.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_2_release_with_registry_images(request):
    """Restore a simplex subcloud running N-2 release from a local backup with registry images.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Central Restore No Install - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_release_no_install(request):
    """Restore a simplex subcloud from its central backup without reinstall.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Restore the subcloud from its central backup without reinstall and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release, with_install=False)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Auto/Factory Restore - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_auto_restore_central_single_simplex_subcloud_n_release(request):
    """Auto-restore a simplex subcloud from its central backup running N release.

    Test Steps:
        1. Select an online simplex subcloud with a central backup available
        2. Auto-restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).auto_restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_auto_restore_local_single_simplex_subcloud_n_release(request):
    """Auto-restore a simplex subcloud from its local backup running N release.

    Test Steps:
        1. Select an online simplex subcloud with a local backup available
        2. Auto-restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).auto_restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_factory_restore_local_single_simplex_subcloud_n_release(request):
    """Factory-restore a simplex subcloud from its factory backup running N release.

    Test Steps:
        1. Select an online simplex subcloud with a factory backup available
        2. Factory-restore the subcloud from its factory backup and wait for the restore to finish
        3. Validate the subcloud is factory-ready (factory-install marker present, cluster healthy).
           A factory-restored subcloud is not managed here: it is at factory baseline and must be
           re-enrolled before it can be managed.
        4. Record per-phase factory restore KPIs from the subcloud auto-restore log

    End state: the subcloud is left unmanaged at factory baseline, reachable only on its
    factory IP with the factory credentials. A following test in the plan must re-enroll it
    before managing it.
    """
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="factory",
        backup_release="N",
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).factory_restore_backup(result.get_name())
    SubcloudFactoryReadyKeywords().validate_subcloud_factory_ready(result.get_name())
    record_factory_restore_kpis(system_controller_ssh, result.get_name())


# --- Central Restore - Duplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_central_single_duplex_subcloud_n_release(request):
    """Restore a duplex subcloud from its central backup running N release.

    Test Steps:
        1. Select an online duplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_central_single_duplex_subcloud_n_minus_1_release(request):
    """Restore a duplex subcloud from its central backup running N-1 release.

    Test Steps:
        1. Select an online duplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_central_single_duplex_subcloud_n_minus_2_release(request):
    """Restore a duplex subcloud from its central backup running N-2 release.

    Test Steps:
        1. Select an online duplex subcloud with a central backup available
        2. Restore the subcloud from its central backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Local Restore - Duplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_release(request):
    """Restore a duplex subcloud from its local backup running N release.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_minus_1_release(request):
    """Restore a duplex subcloud from its local backup running N-1 release.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_minus_2_release(request):
    """Restore a duplex subcloud from its local backup running N-2 release.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Local Restore With Registry Images - Duplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_release_with_registry_images(request):
    """Restore a duplex subcloud running N release from a local backup with registry images.

    Consumes the backup produced by
    test_backup_create_local_single_duplex_subcloud_n_release_with_registry_images.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_minus_1_release_with_registry_images(request):
    """Restore a duplex subcloud running N-1 release from a local backup with registry images.

    Consumes the backup produced by
    test_backup_create_local_single_duplex_subcloud_n_minus_1_release_with_registry_images.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_duplex
def test_backup_restore_local_single_duplex_subcloud_n_minus_2_release_with_registry_images(request):
    """Restore a duplex subcloud running N-2 release from a local backup with registry images.

    Consumes the backup produced by
    test_backup_create_local_single_duplex_subcloud_n_minus_2_release_with_registry_images.

    Test Steps:
        1. Select an online duplex subcloud with a local backup available
        2. Restore the subcloud from its local backup including registry images and verify it completes
        3. Manage the restored subcloud
        4. Validate the subcloud cluster is healthy
    """
    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.DUPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release, registry=True)
    manage_and_validate_health(system_controller_ssh, result.get_name())


# --- Restore From System Controller 1 - Simplex ---


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its central backup driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a central backup available
        3. Restore the subcloud from its central backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its local backup driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a local backup available
        3. Restore the subcloud from its local backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_1_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its central backup running N-1 release driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a central backup available
        3. Restore the subcloud from its central backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_central_single_simplex_subcloud_n_minus_2_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its central backup running N-2 release driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a central backup available
        3. Restore the subcloud from its central backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="central",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_central_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_1_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its local backup running N-1 release driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a local backup available
        3. Restore the subcloud from its local backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N-1"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())


@mark.p2
@mark.lab_has_subcloud
@mark.subcloud_lab_is_simplex
def test_backup_restore_local_single_simplex_subcloud_n_minus_2_release_from_system_controller_1(request):
    """Restore a simplex subcloud from its local backup running N-2 release driven from controller-1.

    Test Steps:
        1. Swact the central cloud to make controller-1 the active system controller
        2. Select an online simplex subcloud with a local backup available
        3. Restore the subcloud from its local backup and verify it completes
        4. Manage the restored subcloud
        5. Validate the subcloud cluster is healthy

    Teardown:
        - Swact the central cloud back to controller-0
    """
    central_ssh = LabConnectionKeywords().get_active_controller_ssh()
    request.addfinalizer(lambda: SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-0"))
    SystemHostSwactKeywords(central_ssh).ensure_controller_is_active("controller-1")

    backup_release = "N-2"
    system_controller_ssh, result = SubcloudPickerKeywords.pick_with_fallback(
        availability=DcManagerSubcloudListAvailabilityEnum.ONLINE,
        backup_mode="local",
        backup_release=backup_release,
        lab_type=LabTypeEnum.SIMPLEX,
    )
    DcManagerSubcloudBackupKeywords(system_controller_ssh).restore_local_backup(result.get_name(), backup_release)
    manage_and_validate_health(system_controller_ssh, result.get_name())
