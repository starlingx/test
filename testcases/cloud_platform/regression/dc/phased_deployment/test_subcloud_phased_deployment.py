import os
import time

from pytest import mark

from config.configuration_manager import ConfigurationManager
from framework.kpi.time_kpi import TimeKPI
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_delete_keywords import DcManagerSubcloudDeleteKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_deploy_keywords import DCManagerSubcloudDeployKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.subcloud_deployment_assets_keywords import SubcloudDeploymentAssetsKeywords
from keywords.cloud_platform.dcmanager.subcloud_picker_keywords import SubcloudPickerKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.sync_files.sync_deployment_assets import SyncDeploymentAssets
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords
from keywords.cloud_platform.yaml.deployment_assets_yaml import DeploymentAssetsHandler
from keywords.files.file_keywords import FileKeywords
from keywords.server.power_keywords import PowerKeywords

# Install/Bootstrap/Config runs for several minutes before it completes, so waiting for the subcloud
# to report the corresponding in-progress state ('installing'/'bootstrapping'/'configuring') gives
# the abort step a real running phase to act on.
PHASE_START_TIMEOUT = 1800
PHASE_START_POLLING_INTERVAL = 30
CONTROLLER_READY_TIMEOUT = 900
CONTROLLER_READY_POLLING_INTERVAL = 30
SERVICES_SETTLED_TIMEOUT = 600
SERVICES_SETTLED_POLLING_INTERVAL = 15
MINIBOOT_CFG = "miniboot.cfg"
MINIBOOT_OVERRIDE_DIR = "/var/miniboot/kickstart-override"
FAULTY_MINIBOOT_FILE = f"{MINIBOOT_OVERRIDE_DIR}/{MINIBOOT_CFG}"
# Install wait timeouts for an install that is expected to fail. When the subcloud never opens SSH (for example
# with the miniboot fault), the install.yml playbook would otherwise wait boot_wait_time=600s +
# wait_for_timeout=3600s before reporting install-failed.
FAST_FAIL_BOOT_WAIT_TIME_SECONDS = 60
FAST_FAIL_WAIT_FOR_TIMEOUT_SECONDS = 900


def _remove_subcloud(ssh_connection: SSHConnection, subcloud_name: str) -> None:
    """Power off, unmanage, and delete a subcloud from a system controller.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller that owns the subcloud.
        subcloud_name (str): Subcloud to remove.
    """
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(ssh_connection)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(ssh_connection)

    get_logger().log_setup_step(f"Power off subcloud '{subcloud_name}'")
    dcm_sc_manager_kw.set_subcloud_poweroff(subcloud_name)

    subcloud = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name)
    if subcloud.get_management() == "managed":
        get_logger().log_setup_step(f"Unmanage subcloud '{subcloud_name}'")
        dcm_sc_manage_output = dcm_sc_manager_kw.get_dcmanager_subcloud_unmanage(subcloud_name, timeout=10)
        get_logger().log_info(f"Management state changed to {dcm_sc_manage_output.get_dcmanager_subcloud_manage_object().get_management()}")

    get_logger().log_setup_step(f"Delete subcloud '{subcloud_name}'")
    DcManagerSubcloudDeleteKeywords(ssh_connection).dcmanager_subcloud_delete(subcloud_name)


def get_undeployed_subcloud_name() -> str:
    """Get an undeployed subcloud name, checking both system controllers.

    Uses pick_undeployed_with_fallback to find a config subcloud not deployed on
    either system controller. If all are deployed, picks one via
    SubcloudPickerKeywords.pick_with_fallback and removes it.

    Returns:
        str: Subcloud name ready for deployment on the primary system controller.
    """
    subcloud_name = SubcloudPickerKeywords.pick_undeployed_with_fallback()
    if subcloud_name is not None:
        return subcloud_name

    get_logger().log_info("All config subclouds are deployed, removing one to free it")
    owner_ssh, result = SubcloudPickerKeywords.pick_with_fallback(present_in_config=True)
    subcloud_name = result.get_name()
    # Fail before removing the subcloud if it cannot be deployed again.
    SubcloudDeploymentAssetsKeywords(LabConnectionKeywords().get_active_controller_ssh()).validate_subcloud_deployment_assets(subcloud_name)
    _remove_subcloud(owner_ssh, subcloud_name)
    return subcloud_name


def wait_for_system_controller_ready(ssh_connection: SSHConnection) -> None:
    """Wait until the system controller reports an active controller and its services have settled.

    A swact or failover can leave the floating IP on a controller whose platform services are
    still starting. Commands sent in that window fail even though the system recovers on its own.

    Args:
        ssh_connection (SSHConnection): SSH connection to the system controller floating IP.
    """
    SystemHostListKeywords(ssh_connection).wait_for_active_controller(timeout=CONTROLLER_READY_TIMEOUT, polling_sleep_time=CONTROLLER_READY_POLLING_INTERVAL)
    SystemHostSwactKeywords(ssh_connection).wait_for_services_settled(timeout=SERVICES_SETTLED_TIMEOUT, poll_interval=SERVICES_SETTLED_POLLING_INTERVAL)


def cleanup_restore_active_controller(controller_name: str) -> None:
    """Make the given controller active again once the system controller is reachable.

    Waits for the platform API first, so a failover still in progress when the test ends
    does not make the restore fail and leave the lab on the wrong controller.

    Args:
        controller_name (str): Controller that must be active after teardown (e.g. "controller-0").
    """
    get_logger().log_teardown_step(f"Restore '{controller_name}' as the active controller")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    SystemHostListKeywords(ssh_connection).wait_for_active_controller(timeout=CONTROLLER_READY_TIMEOUT, polling_sleep_time=CONTROLLER_READY_POLLING_INTERVAL)
    swact_kw = SystemHostSwactKeywords(ssh_connection)
    if not SystemHostListKeywords(ssh_connection).is_active_controller(controller_name):
        swact_kw.wait_for_standby_available()
        swact_kw.ensure_controller_is_active(controller_name)
    swact_kw.wait_for_services_settled(timeout=SERVICES_SETTLED_TIMEOUT, poll_interval=SERVICES_SETTLED_POLLING_INTERVAL)


def inject_install_fault(ssh_connection: SSHConnection) -> None:
    """Override the miniboot kickstart so the next subcloud install fails.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active system controller.
    """
    file_kw = FileKeywords(ssh_connection)
    sw_version = SystemShowKeywords(ssh_connection).system_show().get_system_show_object().get_software_version()
    miniboot_file = f"/var/www/pages/feed/rel-{sw_version}/kickstart/{MINIBOOT_CFG}"
    temp_miniboot_file = f"/tmp/{MINIBOOT_CFG}"

    file_kw.copy_file(miniboot_file, temp_miniboot_file)
    file_kw.replace_line_matching(temp_miniboot_file, r"^\. /tmp/lat/ks_functions\.sh.*", '&\\nreport_failure_with_msg "Injected Fault"')
    file_kw.create_directory_with_sudo(MINIBOOT_OVERRIDE_DIR)
    file_kw.move_file(temp_miniboot_file, FAULTY_MINIBOOT_FILE, sudo=True)


def cleanup_install_fault(ssh_connection: SSHConnection) -> None:
    """Remove the miniboot kickstart override if it exists.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active system controller.
    """
    get_logger().log_teardown_step("Remove miniboot kickstart override")
    file_kw = FileKeywords(ssh_connection)
    if file_kw.file_exists(FAULTY_MINIBOOT_FILE):
        file_kw.delete_file(FAULTY_MINIBOOT_FILE)


def create_fast_fail_install_file(
    ssh_connection: SSHConnection,
    subcloud_name: str,
    fast_fail_install_file: str,
    boot_wait_time_seconds: int = FAST_FAIL_BOOT_WAIT_TIME_SECONDS,
    wait_for_timeout_seconds: int = FAST_FAIL_WAIT_FOR_TIMEOUT_SECONDS,
) -> None:
    """Create a copy of the subcloud install-values file with shortened install wait timeouts.

    The copy is meant for an install that is expected to fail, so the failure is reported
    in minutes instead of over an hour. Later phases should use the original file.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active system controller.
        subcloud_name (str): Subcloud whose deployment asset install-values file is copied.
        fast_fail_install_file (str): Remote path of the copy to create.
        boot_wait_time_seconds (int): Value for boot_wait_time. Defaults to FAST_FAIL_BOOT_WAIT_TIME_SECONDS.
        wait_for_timeout_seconds (int): Value for wait_for_timeout. Defaults to FAST_FAIL_WAIT_FOR_TIMEOUT_SECONDS.
    """
    file_kw = FileKeywords(ssh_connection)
    install_file = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name).get_install_file()
    file_kw.copy_file(install_file, fast_fail_install_file)
    # Leading newline guards against a source file with no trailing newline
    file_kw.append_to_file(fast_fail_install_file, f"\nboot_wait_time: {boot_wait_time_seconds}\nwait_for_timeout: {wait_for_timeout_seconds}")
    get_logger().log_info(f"Created '{fast_fail_install_file}' with boot_wait_time={boot_wait_time_seconds}s, wait_for_timeout={wait_for_timeout_seconds}s")


def cleanup_fast_fail_install_file(ssh_connection: SSHConnection, fast_fail_install_file: str) -> None:
    """Delete the shortened-timeout install-values file if it exists.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active system controller.
        fast_fail_install_file (str): Remote path of the file to delete.
    """
    get_logger().log_teardown_step(f"Delete install-values file '{fast_fail_install_file}'")
    file_kw = FileKeywords(ssh_connection)
    if file_kw.file_exists(fast_fail_install_file):
        file_kw.delete_file(fast_fail_install_file)


@mark.p0
@mark.lab_has_subcloud
def test_phased_deployment(request):
    """Test Phased deployment steps for subcloud deployment.

    Test Steps:
        - log onto system controller
        - get the ssh connection to the active controller
        - check first to see if there is an undeployed subcloud if yes run test
        - If we don't have a subcloud that is undeployed, remove it and then run the test.
        - execute the phased deployment create
        - execute the phased deployment install
        - execute the phased deployment bootstrap
        - execute the phased deployment config
        - execute the phased deployment complete
        - execute the subcloud manage
        - validate the subcloud sync status is in-sync
        - validate the subcloud cluster health
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    subcloud_name = get_undeployed_subcloud_name()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    # dcmanager subcloud deploy create
    time_kpi_start_create = TimeKPI(time.time())
    get_logger().log_info(f"dcmanager subcloud deploy create {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)
    time_kpi_start_create.log_elapsed_time(time.time(), "time taken subcloud deploy create")

    # dcmanager subcloud deploy install
    time_kpi_start_install = TimeKPI(time.time())
    get_logger().log_info(f"dcmanager subcloud deploy install {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)
    time_kpi_start_install.log_elapsed_time(time.time(), "time taken subcloud deploy install")

    # dcmanager subcloud deploy bootstrap
    time_kpi_start_bootstrap = TimeKPI(time.time())
    get_logger().log_info(f"dcmanager subcloud deploy bootstrap {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)
    time_kpi_start_bootstrap.log_elapsed_time(time.time(), "time taken subcloud deploy bootstrap")

    # dcmanager subcloud deploy config
    time_kpi_start_config = TimeKPI(time.time())
    get_logger().log_info(f"dcmanager subcloud deploy config {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name)
    time_kpi_start_config.log_elapsed_time(time.time(), "time taken subcloud deploy config")

    # dcmanager subcloud manage
    get_logger().log_info(f"dcmanager subcloud manage {subcloud_name}.")
    dcmanager_subcloud_manage_output = dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)
    manage_status = dcmanager_subcloud_manage_output.get_dcmanager_subcloud_manage_object().get_management()
    get_logger().log_info(f"The management state of the subcloud {subcloud_name} is {manage_status}")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    DcManagerSubcloudListKeywords(primary_ssh).validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p3
@mark.lab_has_subcloud
def test_subcloud_deploy_resume_from_bootstrap_complete(request):
    """Resume the subcloud deployment from the bootstrap-complete state.

    Runs the phased deployment through bootstrap, confirms the subcloud reports
    bootstrap-complete, then resumes the deployment through to complete. Does not test
    resume from other states.

    Preconditions:
        - System controller accessible
        - Lab has at least one subcloud with deployment assets configured

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install
        3. Execute phased deploy bootstrap and wait for the subcloud to reach bootstrap-
           complete
        4. Resume the deployment and wait for the subcloud to reach complete
        5. Manage the subcloud and wait for it to be managed
        6. Validate the subcloud sync status is in-sync
        7. Validate the subcloud cluster health

    Teardown:
        None
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy bootstrap for subcloud '{subcloud_name}' and wait for it to reach bootstrap-complete")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)

    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p3
@mark.lab_has_subcloud
def test_subcloud_deploy_abort_resume_during_install(request):
    """Abort the subcloud deployment during the install phase and resume it.

    Aborts an in-progress install, confirms the subcloud reports install-aborted, then resumes the deployment through to complete. Does not test abort during other phases.

    Preconditions:
        - System controller accessible
        - Lab has at least one subcloud with deployment assets configured

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install without waiting for completion
        3. Wait for the subcloud to report installing
        4. Abort the deployment and validate the subcloud reaches install-aborted and its controllers are powered off
        5. Resume the deployment and validate the subcloud reaches complete
        6. Manage the subcloud and validate it is managed
        7. Validate the subcloud sync status is in-sync
        8. Validate the subcloud cluster health

    Teardown:
        None
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}' without waiting for completion")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, wait_for_status=False)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to report 'installing'")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="installing",
        validation_description=f"Subcloud {subcloud_name} deploy status is installing",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["install-failed", "install-complete"],
    )

    get_logger().log_test_case_step(f"Abort deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "install-aborted")
    validate_equals(PowerKeywords(primary_ssh).is_subcloud_powered_off(subcloud_name), True, f"Subcloud '{subcloud_name}' controllers are powered off")

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)

    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p0
@mark.lab_has_subcloud
def test_subcloud_deploy_abort_resume(request):
    """Test Phased deployment steps for subcloud deployment.

    Test Steps:
        - log onto system controller
        - get the ssh connection to the active controller
        - check first to see if there is an undeployed subcloud if yes run test
        - If we don't have a subcloud that is undeployed, remove it and then run the test.
        - execute the phased deployment create
        - execute the phased deployment install
        - execute the phased deployment bootstrap
        - wait for the subcloud to report it is bootstrapping
        - execute the phased deployment abort
        - execute the phased deployment resume
        - execute the subcloud manage
        - validate the subcloud sync status is in-sync
        - validate the subcloud cluster health
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    subcloud_name = get_undeployed_subcloud_name()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    # dcmanager subcloud deploy create
    get_logger().log_info(f"dcmanager subcloud deploy create {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    # dcmanager subcloud deploy install
    get_logger().log_info(f"dcmanager subcloud deploy install {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    # dcmanager subcloud deploy bootstrap
    get_logger().log_info(f"dcmanager subcloud deploy bootstrap {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name, wait_for_status=False)

    # Wait for the subcloud to actually enter 'bootstrapping' before aborting. Waiting on the
    # reported state rather than a fixed sleep means the abort is issued as soon as bootstrap is
    # genuinely in progress, and the test fails fast if bootstrap never starts.
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)
    get_logger().log_info(f"Waiting for subcloud {subcloud_name} to report 'bootstrapping'.")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="bootstrapping",
        validation_description=f"Subcloud {subcloud_name} deploy status is bootstrapping",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["bootstrap-failed", "bootstrap-complete"],
    )

    # dcmanager subcloud deploy abort
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    get_logger().log_info(f"dcmanager subcloud deploy abort {subcloud_name}.")
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "bootstrap-aborted")
    # dcmanager subcloud deploy resume
    time_kpi_start_resume = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)
    time_kpi_start_resume.log_elapsed_time(time.time(), "time taken subcloud deploy resume")

    # dcmanager subcloud manage
    get_logger().log_info(f"dcmanager subcloud manage {subcloud_name}.")
    dcmanager_subcloud_manage_output = dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)
    manage_status = dcmanager_subcloud_manage_output.get_dcmanager_subcloud_manage_object().get_management()
    get_logger().log_info(f"The management state of the subcloud {subcloud_name} is {manage_status}")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p3
@mark.lab_has_subcloud
def test_subcloud_deploy_abort_resume_during_config(request):
    """Abort the subcloud deployment during the config phase and resume it.

    Aborts an in-progress config, confirms the subcloud reports config-aborted, then resumes the deployment through to complete. Does not test abort during other phases.

    Preconditions:
        - System controller accessible
        - Lab has at least one subcloud with deployment assets configured

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install
        3. Execute phased deploy bootstrap
        4. Execute phased deploy config without waiting for completion
        5. Wait for the subcloud to report configuring
        6. Abort the deployment and validate the subcloud reaches config-aborted
        7. Resume the deployment and validate the subcloud reaches complete
        8. Manage the subcloud and validate it is managed
        9. Validate the subcloud sync status is in-sync
        10. Validate the subcloud cluster health

    Teardown:
        None
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy bootstrap for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy config for subcloud '{subcloud_name}' without waiting for completion")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name, wait_for_status=False)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to report 'configuring'")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="configuring",
        validation_description=f"Subcloud {subcloud_name} deploy status is configuring",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["config-failed", "complete"],
    )

    get_logger().log_test_case_step(f"Abort deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "config-aborted")

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)

    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.lab_has_subcloud
def test_bootstrap_failure_replay():
    """Test bootstrap failure and resume

    Test Steps:
        - log onto system controller
        - get the ssh connection to the active controller
        - check first to see if there is an undeployed subcloud if yes run test
        - If we don't have a subcloud that is undeployed, remove it and then run the test.
        - backup the original bootstrap values yaml file
        - download the bootstrap values yaml file
        - inject the wrong docker registery
        - execute the phased deployment create
        - execute the phased deployment install
        - execute the phased deployment bootstrap
        - wait for bootstrap to fail
        - restore original bootstrap values yaml file
        - execute the phased deployment resume
        - execute the subcloud manage
        - validate the subcloud sync status is in-sync
        - validate the subcloud cluster health
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    subcloud_name = get_undeployed_subcloud_name()

    # Get the subcloud deployment assets
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    bootstrap_file = sc_assets.get_bootstrap_file()
    directory, local_bootstrap_file = os.path.split(bootstrap_file)
    bootstrap_bkup_file = f"{bootstrap_file}.bkup"

    # backup the file before editing
    FileKeywords(primary_ssh).copy_file(bootstrap_file, bootstrap_bkup_file)
    # download file before for updation
    FileKeywords(primary_ssh).download_file(bootstrap_file, local_bootstrap_file)

    # download bootstrap values file
    bootstrap_yaml_obj = DeploymentAssetsHandler(local_bootstrap_file)
    bootstrap_yaml_obj.inject_wrong_bootstrap_value()
    # upload file
    FileKeywords(primary_ssh).upload_file(local_bootstrap_file, bootstrap_file)

    # deploy the subcloud with wrong values
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)

    # dcmanager subcloud deploy create
    get_logger().log_info(f"dcmanager subcloud deploy create {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    # dcmanager subcloud deploy install
    get_logger().log_info(f"dcmanager subcloud deploy install {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    # dcmanager subcloud deploy bootstrap
    get_logger().log_info(f"dcmanager subcloud deploy bootstrap {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name, wait_for_status=False)
    dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)
    dc_manager_sc_list_kw.validate_subcloud_status(subcloud_name, "bootstrap-failed")

    # restore original file
    FileKeywords(primary_ssh).rename_file(bootstrap_bkup_file, bootstrap_file)

    # dcmanager subcloud deploy resume
    time_kpi_start_resume = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)
    time_kpi_start_resume.log_elapsed_time(time.time(), "time taken subcloud deploy resume")
    # dcmanager subcloud deploy config
    get_logger().log_info(f"dcmanager subcloud deploy config {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name)

    # dcmanager subcloud manage
    get_logger().log_info(f"dcmanager subcloud manage {subcloud_name}.")
    dcmanager_subcloud_manage_output = dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)
    manage_status = dcmanager_subcloud_manage_output.get_dcmanager_subcloud_manage_object().get_management()
    get_logger().log_info(f"The management state of the subcloud {subcloud_name} is {manage_status}")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dc_manager_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p2
@mark.lab_has_subcloud
def test_bootstrap_replay_after_successful_bootstrap(request):
    """Test bootstrap replay after a successful initial bootstrap (subcloud stays locked).

    Runs a phased subcloud deployment, lets the initial bootstrap complete
    successfully (host stays locked, not unlocked), then modifies a bootstrap value
    and re-runs bootstrap (replay). Validates that the replay completes successfully
    without the shutdown_services "ipv6: Address not found" failure, then finishes the
    deployment through config and manage.

    Unlike test_bootstrap_failure_replay, the initial bootstrap must SUCCEED here; the
    value is changed only after the first bootstrap completes.

    Preconditions:
        - System controller accessible
        - Lab has at least one subcloud with deployment assets configured
        - Subcloud bootstrap-values file has an IPv6 management_end_address

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud
        - Back up the original bootstrap-values.yaml

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install
        3. Execute phased deploy bootstrap and wait for it to reach bootstrap-complete (not unlocked)
        4. Modify management_end_address in bootstrap-values.yaml and upload it
        5. Re-run bootstrap (replay) and wait for it to reach bootstrap-complete
        6. Execute phased deploy config and wait for the subcloud to reach complete
        7. Manage the subcloud and wait for it to be managed
        8. Validate the subcloud sync status is in-sync
        9. Validate the subcloud cluster health

    Teardown:
        - Restore the original bootstrap-values.yaml
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    subcloud_name = get_undeployed_subcloud_name()

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dc_manager_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_setup_step(f"Locate bootstrap-values file for subcloud '{subcloud_name}'")
    deployment_assets_config = ConfigurationManager.get_deployment_assets_config()
    sc_assets = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name)
    bootstrap_file = sc_assets.get_bootstrap_file()
    local_bootstrap_file = os.path.basename(bootstrap_file)
    bootstrap_bkup_file = f"{bootstrap_file}.bkup"

    get_logger().log_setup_step(f"Back up original bootstrap-values file '{bootstrap_file}'")
    FileKeywords(primary_ssh).copy_file(bootstrap_file, bootstrap_bkup_file)

    def restore_bootstrap_file():
        get_logger().log_teardown_step(f"Restore original bootstrap-values file '{bootstrap_file}'")
        FileKeywords(primary_ssh).rename_file(bootstrap_bkup_file, bootstrap_file)

    request.addfinalizer(restore_bootstrap_file)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy bootstrap for subcloud '{subcloud_name}' and wait for success")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)

    get_logger().log_test_case_step(f"Modify management_end_address in bootstrap-values file for subcloud '{subcloud_name}'")
    FileKeywords(primary_ssh).download_file(bootstrap_file, local_bootstrap_file)
    bootstrap_yaml_obj = DeploymentAssetsHandler(local_bootstrap_file)
    bootstrap_yaml_obj.modify_management_end_address()
    FileKeywords(primary_ssh).upload_file(local_bootstrap_file, bootstrap_file)

    get_logger().log_test_case_step(f"Re-run bootstrap (replay) for subcloud '{subcloud_name}' with modified values")
    time_kpi_start_replay = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)
    time_kpi_start_replay.log_elapsed_time(time.time(), "time taken subcloud deploy bootstrap replay")

    get_logger().log_test_case_step(f"Execute phased deploy config for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name)

    get_logger().log_test_case_step(f"Manage subcloud '{subcloud_name}'")
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)
    dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dc_manager_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p3
@mark.lab_has_subcloud
def test_install_failure_resume(request):
    """Resume the subcloud deployment after the install phase fails.

    Overrides the miniboot.cfg kickstart on the system controller with a faulty copy so
    the subcloud install fails, validates the subcloud reports install-failed, removes
    the override, then resumes the deployment through to complete. Does not test
    failures in other phases.

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)
        - Determine the system controller software version
        - Create an install-values file with shortened install wait timeouts

    Test Steps:
        1. Inject a fault into the miniboot.cfg kickstart override
        2. Execute phased deploy create
        3. Execute phased deploy install and validate the subcloud reaches install-
           failed
        4. Remove the miniboot.cfg kickstart override
        5. Resume the deployment and validate the subcloud reaches complete
        6. Manage the subcloud
        7. Validate the subcloud sync status is in-sync
        8. Validate the subcloud cluster health

    Teardown:
        - Delete the install-values file with shortened wait timeouts
        - Delete the miniboot.cfg kickstart override
    """
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()
    file_kw = FileKeywords(primary_ssh)
    subcloud_name = get_undeployed_subcloud_name()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_manager_kw = DcManagerSubcloudManagerKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_setup_step("Determine the system controller software version")
    sw_version = SystemShowKeywords(primary_ssh).system_show().get_system_show_object().get_software_version()
    get_logger().log_info(f"System controller software version: {sw_version}")

    miniboot_cfg = "miniboot.cfg"
    miniboot_file = f"/var/www/pages/feed/rel-{sw_version}/kickstart/{miniboot_cfg}"
    override_dir = "/var/miniboot/kickstart-override"
    faulty_miniboot_file = f"{override_dir}/{miniboot_cfg}"

    def clean_up_miniboot_override():
        if file_kw.file_exists(faulty_miniboot_file):
            file_kw.delete_file(faulty_miniboot_file)

    request.addfinalizer(clean_up_miniboot_override)

    get_logger().log_setup_step("Create install-values file with shortened install wait timeouts")
    # The shortened install-values file is used only for the install that is expected to fail;
    # the resume uses the original install-values file.
    install_file = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name).get_install_file()
    fast_fail_install_file = f"/tmp/{subcloud_name}_install_values_fast_fail.yaml"
    request.addfinalizer(lambda: cleanup_fast_fail_install_file(primary_ssh, fast_fail_install_file))
    create_fast_fail_install_file(primary_ssh, subcloud_name, fast_fail_install_file)

    temp_miniboot_file = f"/tmp/{miniboot_cfg}"
    file_kw.copy_file(miniboot_file, temp_miniboot_file)
    get_logger().log_test_case_step(f"Inject fault into the {miniboot_cfg} override")
    file_kw.replace_line_matching(temp_miniboot_file, r"^\. /tmp/lat/ks_functions\.sh.*", '&\\nreport_failure_with_msg "Injected Fault"')
    file_kw.create_directory_with_sudo(override_dir)
    file_kw.move_file(temp_miniboot_file, faulty_miniboot_file, sudo=True)

    get_logger().log_info(f"dcmanager subcloud deploy create {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_info(f"dcmanager subcloud deploy install {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, wait_for_status=False, install_file=fast_fail_install_file)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "install-failed")

    clean_up_miniboot_override()

    get_logger().log_info(f"dcmanager subcloud deploy resume {subcloud_name}.")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name, install_file=install_file)

    get_logger().log_info(f"dcmanager subcloud manage {subcloud_name}.")
    dcmanager_subcloud_manage_output = dcm_sc_manager_kw.get_dcmanager_subcloud_manage(subcloud_name, timeout=60)
    manage_status = dcmanager_subcloud_manage_output.get_dcmanager_subcloud_manage_object().get_management()
    get_logger().log_info(f"The management state of the subcloud {subcloud_name} is {manage_status}")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' sync status is in-sync")
    dcm_sc_list_kw.validate_subcloud_sync_status(subcloud_name, "in-sync")

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' health")
    subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
    HealthKeywords(subcloud_ssh).validate_healty_cluster()


@mark.p3
@mark.lab_has_subcloud
def test_subcloud_install_timeout(request):
    """Verify the subcloud install fails when the install wait timeouts expire.

    Runs the install phase with install-values overrides that shorten the wait for the
    subcloud to boot and open SSH, so the wait expires before the install can finish,
    and validates the subcloud reports install-failed. Does not inject an install fault
    and does not test resume after the failure.

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)
        - Create an install-values file with shortened wait timeouts

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install with the shortened timeouts and validate the
           subcloud reaches install-failed

    Teardown:
        - Delete the install-values file with shortened timeouts
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    # A real install takes far longer than this wait, so the playbook times out waiting for the subcloud
    # to come up on SSH. The shorter wait_for_timeout keeps the test faster than the helper default.
    short_wait_for_timeout_seconds = 300
    short_timeout_install_file = f"/tmp/{subcloud_name}_install_values_short_timeout.yaml"
    request.addfinalizer(lambda: cleanup_fast_fail_install_file(primary_ssh, short_timeout_install_file))

    get_logger().log_setup_step("Create install-values file with shortened wait timeouts")
    create_fast_fail_install_file(primary_ssh, subcloud_name, short_timeout_install_file, wait_for_timeout_seconds=short_wait_for_timeout_seconds)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}' with shortened timeouts and validate it reaches install-failed")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, wait_for_status=False, install_file=short_timeout_install_file)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "install-failed")


@mark.p3
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_subcloud_deploy_abort_during_install_swact_resume(request):
    """Abort the subcloud deployment during the install phase, swact the system controller, and resume it.

    Aborts an in-progress install, swacts the system controller once the subcloud
    reports install-aborted, confirms the aborted state survives the swact, then resumes
    the deployment through to complete from the new active controller. Does not test
    swact while a phase is running or abort during other phases.

    Setup:
        - Get active-controller SSH connection
        - Wait for the system controller to report an active controller with settled
          services
        - Sync deployment assets to the standby controller
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install without waiting for completion
        3. Wait for the subcloud to report installing
        4. Abort the deployment and validate the subcloud reaches install-aborted and its controllers are powered off
        5. Swact the system controller and wait for services to settle
        6. Validate the subcloud is still install-aborted on the new active controller
        7. Resume the deployment and validate the subcloud reaches complete

    Teardown:
        - Wait for the system controller to be reachable, then restore the original
          active controller
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Wait for the system controller to be ready")
    wait_for_system_controller_ready(primary_ssh)
    original_active_controller = SystemHostListKeywords(primary_ssh).get_active_controller().get_host_name()

    get_logger().log_setup_step("Sync deployment assets to the standby controller")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    request.addfinalizer(lambda: cleanup_restore_active_controller(original_active_controller))

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}' without waiting for completion")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, wait_for_status=False)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to report 'installing'")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="installing",
        validation_description=f"Subcloud {subcloud_name} deploy status is installing",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["install-failed", "install-complete"],
    )

    get_logger().log_test_case_step(f"Abort deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "install-aborted")
    validate_equals(PowerKeywords(primary_ssh).is_subcloud_powered_off(subcloud_name), True, f"Subcloud '{subcloud_name}' controllers are powered off")

    get_logger().log_test_case_step("Swact the system controller and wait for services to settle")
    SystemHostSwactKeywords(primary_ssh).host_swact()
    wait_for_system_controller_ready(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' is still install-aborted on the new active controller")
    new_active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(new_active_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(new_active_ssh)
    deploy_status_after_swact = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status_after_swact, "install-aborted", f"Subcloud {subcloud_name} deploy status after swact")

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    time_kpi_start_resume = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)
    time_kpi_start_resume.log_elapsed_time(time.time(), "time taken subcloud deploy resume after swact")
    deploy_status = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status, "complete", "Subcloud deploy status after resume")


@mark.p3
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_subcloud_deploy_abort_during_bootstrap_swact_resume(request):
    """Abort the subcloud deployment during the bootstrap phase, swact the system controller, and resume it.

    Aborts an in-progress bootstrap, swacts the system controller once the subcloud
    reports bootstrap-aborted, confirms the aborted state survives the swact, then
    resumes the deployment through to complete from the new active controller. Does not
    test swact while a phase is running or abort during other phases.

    Setup:
        - Get active-controller SSH connection
        - Wait for the system controller to report an active controller with settled
          services
        - Sync deployment assets to the standby controller
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install
        3. Execute phased deploy bootstrap without waiting for completion
        4. Wait for the subcloud to report bootstrapping
        5. Abort the deployment and validate the subcloud reaches bootstrap-aborted
        6. Swact the system controller and wait for services to settle
        7. Validate the subcloud is still bootstrap-aborted on the new active controller
        8. Resume the deployment and validate the subcloud reaches complete

    Teardown:
        - Wait for the system controller to be reachable, then restore the original
          active controller
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Wait for the system controller to be ready")
    wait_for_system_controller_ready(primary_ssh)
    original_active_controller = SystemHostListKeywords(primary_ssh).get_active_controller().get_host_name()

    get_logger().log_setup_step("Sync deployment assets to the standby controller")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    request.addfinalizer(lambda: cleanup_restore_active_controller(original_active_controller))

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy bootstrap for subcloud '{subcloud_name}' without waiting for completion")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name, wait_for_status=False)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to report 'bootstrapping'")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="bootstrapping",
        validation_description=f"Subcloud {subcloud_name} deploy status is bootstrapping",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["bootstrap-failed", "bootstrap-complete"],
    )

    get_logger().log_test_case_step(f"Abort deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "bootstrap-aborted")

    get_logger().log_test_case_step("Swact the system controller and wait for services to settle")
    SystemHostSwactKeywords(primary_ssh).host_swact()
    wait_for_system_controller_ready(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' is still bootstrap-aborted on the new active controller")
    new_active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(new_active_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(new_active_ssh)
    deploy_status_after_swact = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status_after_swact, "bootstrap-aborted", f"Subcloud {subcloud_name} deploy status after swact")

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    time_kpi_start_resume = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)
    time_kpi_start_resume.log_elapsed_time(time.time(), "time taken subcloud deploy resume after swact")
    deploy_status = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status, "complete", "Subcloud deploy status after resume")


@mark.p3
@mark.lab_has_subcloud
@mark.lab_has_standby_controller
def test_subcloud_deploy_abort_during_config_swact_resume(request):
    """Abort the subcloud deployment during the config phase, swact the system controller, and resume it.

    Aborts an in-progress config, swacts the system controller once the subcloud reports
    config-aborted, confirms the aborted state survives the swact, then resumes the
    deployment through to complete from the new active controller. Does not test swact
    while a phase is running or abort during other phases.

    Setup:
        - Get active-controller SSH connection
        - Wait for the system controller to report an active controller with settled
          services
        - Sync deployment assets to the standby controller
        - Select an undeployed subcloud (removing a deployed one if needed)

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install
        3. Execute phased deploy bootstrap
        4. Execute phased deploy config without waiting for completion
        5. Wait for the subcloud to report configuring
        6. Abort the deployment and validate the subcloud reaches config-aborted
        7. Swact the system controller and wait for services to settle
        8. Validate the subcloud is still config-aborted on the new active controller
        9. Resume the deployment and validate the subcloud reaches complete

    Teardown:
        - Wait for the system controller to be reachable, then restore the original
          active controller
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Wait for the system controller to be ready")
    wait_for_system_controller_ready(primary_ssh)
    original_active_controller = SystemHostListKeywords(primary_ssh).get_active_controller().get_host_name()

    get_logger().log_setup_step("Sync deployment assets to the standby controller")
    SyncDeploymentAssets(primary_ssh).sync_assets()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    request.addfinalizer(lambda: cleanup_restore_active_controller(original_active_controller))

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy bootstrap for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_bootstrap(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy config for subcloud '{subcloud_name}' without waiting for completion")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_config(subcloud_name, wait_for_status=False)

    get_logger().log_test_case_step(f"Wait for subcloud '{subcloud_name}' to report 'configuring'")
    validate_equals_with_retry(
        function_to_execute=lambda: dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status(),
        expected_value="configuring",
        validation_description=f"Subcloud {subcloud_name} deploy status is configuring",
        timeout=PHASE_START_TIMEOUT,
        polling_sleep_time=PHASE_START_POLLING_INTERVAL,
        failure_values=["config-failed", "complete"],
    )

    get_logger().log_test_case_step(f"Abort deployment for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_abort(subcloud_name)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "config-aborted")

    get_logger().log_test_case_step("Swact the system controller and wait for services to settle")
    SystemHostSwactKeywords(primary_ssh).host_swact()
    wait_for_system_controller_ready(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step(f"Validate subcloud '{subcloud_name}' is still config-aborted on the new active controller")
    new_active_ssh = LabConnectionKeywords().get_active_controller_ssh()
    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(new_active_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(new_active_ssh)
    deploy_status_after_swact = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status_after_swact, "config-aborted", f"Subcloud {subcloud_name} deploy status after swact")

    get_logger().log_test_case_step(f"Resume deployment for subcloud '{subcloud_name}'")
    time_kpi_start_resume = TimeKPI(time.time())
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_resume(subcloud_name)
    time_kpi_start_resume.log_elapsed_time(time.time(), "time taken subcloud deploy resume after swact")
    deploy_status = dcm_sc_list_kw.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name).get_deploy_status()
    validate_equals(deploy_status, "complete", "Subcloud deploy status after resume")


@mark.p3
@mark.lab_has_subcloud
def test_subcloud_redeploy_after_install_failure(request):
    """Redeploy a subcloud whose install failed.

    Forces the subcloud install to fail, removes the fault, and redeploys the subcloud
    with 'dcmanager subcloud redeploy'. Validates that the redeploy completes. Does not
    test redeploy from other deploy states or with a different release.

    Setup:
        - Get active-controller SSH connection
        - Select an undeployed subcloud (removing a deployed one if needed)
        - Create an install-values file with shortened install wait timeouts
        - Inject an install fault through the miniboot kickstart override

    Test Steps:
        1. Execute phased deploy create
        2. Execute phased deploy install with the shortened install-values file without
           waiting for completion and validate the subcloud reaches install-failed
        3. Remove the injected install fault
        4. Redeploy the subcloud and validate the subcloud reaches complete

    Teardown:
        - Remove the miniboot kickstart override
        - Delete the install-values file with shortened wait timeouts
    """
    get_logger().log_setup_step("Get active controller SSH connection")
    primary_ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Select an undeployed subcloud")
    subcloud_name = get_undeployed_subcloud_name()
    get_logger().log_info(f"Selected subcloud: {subcloud_name}")

    dcm_sc_deploy_kw = DCManagerSubcloudDeployKeywords(primary_ssh)
    dcm_sc_list_kw = DcManagerSubcloudListKeywords(primary_ssh)

    fast_fail_install_file = f"/tmp/{subcloud_name}_install_values_fast_fail.yaml"
    request.addfinalizer(lambda: cleanup_fast_fail_install_file(primary_ssh, fast_fail_install_file))
    get_logger().log_setup_step("Create install-values file with shortened install wait timeouts")
    create_fast_fail_install_file(primary_ssh, subcloud_name, fast_fail_install_file)

    request.addfinalizer(lambda: cleanup_install_fault(primary_ssh))
    get_logger().log_setup_step("Inject an install fault through the miniboot kickstart override")
    inject_install_fault(primary_ssh)

    get_logger().log_test_case_step(f"Execute phased deploy create for subcloud '{subcloud_name}'")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_create(subcloud_name)

    get_logger().log_test_case_step(f"Execute phased deploy install for subcloud '{subcloud_name}' with shortened timeouts and validate it fails")
    dcm_sc_deploy_kw.dcmanager_subcloud_deploy_install(subcloud_name, wait_for_status=False, install_file=fast_fail_install_file)
    dcm_sc_list_kw.validate_subcloud_status(subcloud_name, "install-failed")

    get_logger().log_test_case_step("Remove the injected install fault")
    cleanup_install_fault(primary_ssh)

    get_logger().log_test_case_step(f"Redeploy subcloud '{subcloud_name}' and validate it reaches complete")
    dcm_sc_deploy_kw.dcmanager_subcloud_redeploy(subcloud_name, wait_for_status=True)
