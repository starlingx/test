import shlex
import time
from typing import List

from config.configuration_manager import ConfigurationManager
from config.lab.objects.lab_type_enum import LabTypeEnum
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.ansible_playbook.ansible_playbook_keywords import AnsiblePlaybookKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_deploy_keywords import DCManagerSubcloudDeployKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_lifecycle_keywords import DcManagerSubcloudLifecycleKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_list_keywords import DcManagerSubcloudListKeywords
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_manager_keywords import DcManagerSubcloudManagerKeywords
from keywords.cloud_platform.dcmanager.subcloud_sx_to_dx_migration_files_keywords import SubcloudSxToDxMigrationFilesKeywords
from keywords.cloud_platform.health.health_keywords import HealthKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_abort_keywords import SystemApplicationAbortKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.controllerfs.system_controllerfs_keywords import SystemControllerFSKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.interface.system_interface_network_keywords import SystemInterfaceNetworkKeywords
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords
from keywords.cloud_platform.system.storage.system_storage_backend_keywords import SystemStorageBackendKeywords
from keywords.files.file_keywords import FileKeywords


class SubcloudSxToDxMigrationKeywords(BaseKeyword):
    """Keywords that prepare and validate an AIO-SX subcloud for the AIO-SX to AIO-DX migration."""

    SIMPLEX_SYSTEM_MODE = "simplex"
    DUPLEX_SYSTEM_MODE = "duplex"
    CONTROLLER_NAMES = ("controller-0", "controller-1")
    OPERATIONAL_HOST_STATE = "unlocked/enabled/available"
    MINIMUM_CONTROLLERS = 2
    CEPH_BACKENDS = ("ceph", "ceph-rook")
    SETTLE_HEALTH_TIMEOUT_IN_SECONDS = 1800
    ROOK_CEPH_BACKEND = "ceph-rook"
    ROOK_CEPH_APP_NAME = "rook-ceph"
    SECOND_CONTROLLER_NAME = "controller-1"
    ROOK_CEPH_APP_TIMEOUT_IN_SECONDS = 1800
    # The unlock is refused while an application is being applied. Each attempt waits this long for a normal apply to finish,
    # then an apply that is still running is aborted. The whole unlock gives up after the total timeout.
    UNLOCK_ATTEMPT_TIMEOUT_IN_SECONDS = 300
    UNLOCK_TOTAL_TIMEOUT_IN_SECONDS = 1800
    ABORT_APP_TIMEOUT_IN_SECONDS = 300
    # Statuses in which an application is not changing, so a host-lock is not refused because of it.
    STABLE_APP_STATUSES = [
        SystemApplicationStatusEnum.APPLIED.value,
        SystemApplicationStatusEnum.APPLY_FAILED.value,
        SystemApplicationStatusEnum.UPLOADED.value,
        SystemApplicationStatusEnum.UPLOAD_FAILED.value,
        SystemApplicationStatusEnum.UPDATE_FAILED.value,
        SystemApplicationStatusEnum.REMOVE_FAILED.value,
    ]
    APPLY_ATTEMPTS = 3

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller of the system controller.
        """
        self.ssh_connection = ssh_connection

    def get_migration_subcloud_name(self) -> str:
        """Get the subcloud that is configured for the AIO-SX to AIO-DX migration.

        A subcloud qualifies when it is declared in the lab config as Duplex with at least two controllers,
        and its deployment assets hold every required playbook variable. The two controllers matter because the lab config tells the restore and power keywords
        which hosts to power off, and the second controller is the server controller-1 is installed on.

        Returns:
            str: Name of the first qualifying subcloud, in lab config order.

        Raises:
            KeywordException: If no subcloud qualifies. The message names the missing settings of each subcloud.
        """
        lab_config = ConfigurationManager.get_lab_config()
        deployment_assets_config = ConfigurationManager.get_deployment_assets_config()

        problems: List[str] = []
        for subcloud_name in lab_config.get_subcloud_names():
            subcloud_config = lab_config.get_subcloud(subcloud_name)
            lab_type = subcloud_config.get_lab_type()
            controller_count = len(subcloud_config.get_controllers())
            if lab_type != LabTypeEnum.DUPLEX.value or controller_count < self.MINIMUM_CONTROLLERS:
                problems.append(f"{subcloud_name}: declared as {lab_type} with {controller_count} controller(s) in the lab config, " f"it needs {LabTypeEnum.DUPLEX.value} with {self.MINIMUM_CONTROLLERS}")
                continue
            if not deployment_assets_config.has_subcloud_deployment_assets(subcloud_name):
                problems.append(f"{subcloud_name}: no entry in deployment_assets.json5")
                continue
            missing = deployment_assets_config.get_subcloud_deployment_assets(subcloud_name).get_missing_sx_to_dx_migration_keys()
            if not missing:
                get_logger().log_info(f"Subcloud '{subcloud_name}' is configured for the SX to DX migration")
                return subcloud_name
            problems.append(f"{subcloud_name}: missing {', '.join(missing)}")

        details = "; ".join(problems) if problems else "the lab config declares no subclouds"
        raise KeywordException(f"No subcloud is configured for the SX to DX migration ({details}).")

    def validate_standard_files_exist(self, subcloud_name: str) -> None:
        """Validate that the standard files of a subcloud exist on the system controller.

        The AIO-SX files and the controller-1 deployment config of the migration are generated from the standard AIO-DX
        bootstrap values, install values and deployment config of the subcloud. Checking that they exist first means the
        run stops before an existing subcloud is deleted, instead of failing after it was removed.

        Args:
            subcloud_name (str): Name of the subcloud that is migrated.

        Raises:
            KeywordException: If any of the files does not exist. The message lists each missing file with its setting.
        """
        subcloud_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
        standard_files = {
            "bootstrap_file": subcloud_assets.get_bootstrap_file(),
            "deployment_config_file": subcloud_assets.get_deployment_config_file(),
            "install_file": subcloud_assets.get_install_file(),
        }
        file_keywords = FileKeywords(self.ssh_connection)
        missing = [f"{setting} ({path})" for setting, path in standard_files.items() if path and not file_keywords.file_exists(path)]
        if missing:
            raise KeywordException(f"Files of subcloud '{subcloud_name}' not found on the system controller: {', '.join(missing)}. The migration files are generated from them.")

    def deploy_simplex_subcloud(self, subcloud_name: str) -> None:
        """Deploy a subcloud as AIO-SX, bring it online and managed, and wait until it is in sync.

        The standard AIO-DX files of the subcloud are checked, and the AIO-SX files are generated from them, before
        anything is changed, so a file that cannot be used stops the run first. If the subcloud already exists, for
        example because an earlier run left it as AIO-DX, it is powered off, unmanaged and deleted, because the
        migration is one-way. The generated files hold secrets, so they are removed as soon as the subcloud is added.

        Args:
            subcloud_name (str): Name of the subcloud to deploy.
        """
        self.validate_standard_files_exist(subcloud_name)

        files_keywords = SubcloudSxToDxMigrationFilesKeywords(self.ssh_connection)
        simplex_files = files_keywords.create_simplex_deployment_files(subcloud_name)
        subcloud_list_keywords = DcManagerSubcloudListKeywords(self.ssh_connection)
        try:
            if subcloud_list_keywords.get_dcmanager_subcloud_list().is_subcloud_in_output(subcloud_name):
                get_logger().log_info(f"Subcloud '{subcloud_name}' already exists, deleting it so it can be deployed as AIO-SX")
                DcManagerSubcloudLifecycleKeywords(self.ssh_connection).delete_subcloud(subcloud_name)

            get_logger().log_info(f"Deploying subcloud '{subcloud_name}' as AIO-SX with files generated from its AIO-DX files")
            DcManagerSubcloudAddKeywords(self.ssh_connection).dcmanager_subcloud_add(
                subcloud_name,
                bootstrap_file=simplex_files.bootstrap_file,
                deploy_config_file=simplex_files.deployment_config_file,
                install_file=simplex_files.install_file,
            )
        finally:
            files_keywords.remove_files(simplex_files.get_paths())

        subcloud_list_keywords.validate_subcloud_availability_status(subcloud_name)
        DcManagerSubcloudManagerKeywords(self.ssh_connection).get_dcmanager_subcloud_manage(subcloud_name, timeout=60)
        subcloud_list_keywords.validate_subcloud_sync_status(subcloud_name, "in-sync")

    def migrate_to_duplex(self, subcloud_name: str) -> None:
        """Migrate a deployed AIO-SX subcloud to AIO-DX and validate it.

        The subcloud must be online, managed and in-sync as AIO-SX. The migration settings come from
        the subcloud's deployment assets. The steps are:
          1. validate AIO-SX mode and cluster health
          2. validate no network is assigned to the loopback interface
          3. set the replication factor to 2 on the Ceph and Rook-Ceph backends that are configured
          4. remove the stored ssh host keys of the subcloud, run the migrate_sx_to_dx.yml playbook and wait for the subcloud to come back online
          5. install and configure controller-1 with a deployment config that only adds controller-1
          6. validate AIO-DX mode and both controllers
          7. with Rook-Ceph, add the floating monitor (an AIO-DX without worker nodes needs it)
          8. validate online/managed/in-sync and cluster health

        The deployment config of step 5 is generated from the standard AIO-DX deployment config of the subcloud. It is first
        generated and removed again before anything is changed, so a standard file that cannot be used stops the run early.
        It is generated again right before step 5, and removed after it, because it holds secrets and because the system
        controller can switch to the other controller during the long playbook: a file written to /tmp at the start would
        then be on the other controller, and the command would not find it.

        Args:
            subcloud_name (str): Name of the AIO-SX subcloud to migrate.
        """
        files_keywords = SubcloudSxToDxMigrationFilesKeywords(self.ssh_connection)
        files_keywords.remove_files([files_keywords.create_controller_1_deployment_config(subcloud_name)])

        subcloud_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
        network_overrides = subcloud_assets.get_sx_to_dx_migration_overrides()
        sysadmin_password = ConfigurationManager.get_lab_config().get_subcloud(subcloud_name).get_admin_credentials().get_password()
        subcloud_list_keywords = DcManagerSubcloudListKeywords(self.ssh_connection)

        get_logger().log_info(f"Validate subcloud '{subcloud_name}' is AIO-SX and healthy")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        self.validate_system_mode(subcloud_ssh, self.SIMPLEX_SYSTEM_MODE)
        self.validate_subcloud_healthy(subcloud_ssh)

        get_logger().log_info("Validate no network is assigned to the loopback interface of controller-0")
        SystemInterfaceNetworkKeywords(subcloud_ssh).validate_no_network_on_loopback("controller-0")

        storage_backend_keywords = SystemStorageBackendKeywords(subcloud_ssh)
        backends = storage_backend_keywords.get_system_storage_backend_list()
        configured_ceph_backends = [backend for backend in self.CEPH_BACKENDS if backends.is_backend_configured(backend)]
        rook_ceph_configured = self.ROOK_CEPH_BACKEND in configured_ceph_backends
        floating_monitor_size = subcloud_assets.get_rook_ceph_floating_monitor_size()
        if rook_ceph_configured and not floating_monitor_size:
            # Fail before anything is changed: the floating monitor is added after the migration and needs its size.
            raise KeywordException(f"The subcloud '{subcloud_name}' uses Rook-Ceph, so rook_ceph_floating_monitor_size (GiB) must be set in its deployment assets.")
        for backend in configured_ceph_backends:
            get_logger().log_info(f"The {backend} backend is configured, setting its replication factor to 2")
            storage_backend_keywords.system_storage_backend_modify(backend, replication=2)
        if not configured_ceph_backends:
            get_logger().log_info("No Ceph backend is configured, no replication change needed")

        self.remove_stale_host_keys(subcloud_name)
        get_logger().log_info(f"Run the migrate_sx_to_dx.yml playbook for subcloud '{subcloud_name}'")
        AnsiblePlaybookKeywords(self.ssh_connection).ansible_playbook_migrate_sx_to_dx(subcloud_name, network_overrides, sysadmin_password, sysadmin_password)
        subcloud_list_keywords.validate_subcloud_availability_status(subcloud_name)

        get_logger().log_info(f"Install and configure controller-1 of subcloud '{subcloud_name}'")
        controller_1_deployment_config_file = files_keywords.create_controller_1_deployment_config(subcloud_name)
        try:
            DCManagerSubcloudDeployKeywords(self.ssh_connection).dcmanager_subcloud_deploy_config(subcloud_name, deploy_config_file=controller_1_deployment_config_file)
        finally:
            files_keywords.remove_files([controller_1_deployment_config_file])

        get_logger().log_info(f"Validate subcloud '{subcloud_name}' is AIO-DX with both controllers operational")
        subcloud_ssh = LabConnectionKeywords().get_subcloud_ssh(subcloud_name)
        self.validate_system_mode(subcloud_ssh, self.DUPLEX_SYSTEM_MODE)
        self.validate_controllers_operational(subcloud_ssh)

        if rook_ceph_configured:
            self.add_rook_ceph_floating_monitor(subcloud_ssh, floating_monitor_size)

        self.validate_subcloud_online_managed_in_sync(subcloud_name)
        self.validate_subcloud_healthy(subcloud_ssh)

    def validate_subcloud_online_managed_in_sync(self, subcloud_name: str) -> None:
        """Validate that a subcloud is online, managed and in-sync in dcmanager.

        Args:
            subcloud_name (str): Name of the subcloud.
        """
        subcloud_list_keywords = DcManagerSubcloudListKeywords(self.ssh_connection)
        subcloud_list_keywords.validate_subcloud_availability_status(subcloud_name)
        subcloud = subcloud_list_keywords.get_dcmanager_subcloud_list().get_subcloud_by_name(subcloud_name)
        validate_equals(subcloud.get_management(), "managed", f"Subcloud '{subcloud_name}' is managed")
        subcloud_list_keywords.validate_subcloud_sync_status(subcloud_name, "in-sync")

    def add_rook_ceph_floating_monitor(self, subcloud_ssh: SSHConnection, size_in_gib: int) -> None:
        """Add the Rook-Ceph floating monitor to a subcloud that was migrated from AIO-SX to AIO-DX.

        An AIO-DX subcloud without worker nodes needs the 'ceph-float' controller filesystem. It cannot be added while
        controller-1 is unlocked, so controller-1 is locked, the filesystem is added, controller-1 is unlocked, and the
        rook-ceph application is reapplied, as in the StarlingX migration procedure.

        The step can be run again after an interruption. If 'ceph-float' exists and controller-1 is unlocked there is nothing to
        do. If 'ceph-float' exists and controller-1 is still locked, the step finishes from the unlock.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
            size_in_gib (int): Size of the floating monitor filesystem in GiB.
        """
        controllerfs_keywords = SystemControllerFSKeywords(subcloud_ssh)
        lock_keywords = SystemHostLockKeywords(subcloud_ssh)
        existing_filesystems = [filesystem.get_name() for filesystem in controllerfs_keywords.get_system_controllerfs_list().get_filesystems()]

        if "ceph-float" in existing_filesystems:
            if not lock_keywords.is_host_locked(self.SECOND_CONTROLLER_NAME):
                get_logger().log_info("The ceph-float filesystem already exists and controller-1 is unlocked, nothing to add")
                return
            get_logger().log_info("The ceph-float filesystem already exists but controller-1 is locked: finishing an interrupted step")
        else:
            get_logger().log_info(f"Adding the Rook-Ceph floating monitor ({size_in_gib} GiB)")
            # An apply that starts by itself when controller-1 becomes available, such as rook-ceph, can still be running, and the
            # lock is rejected while any application is in transition. Let every application finish first. A failed apply is not in transition.
            SystemApplicationListKeywords(subcloud_ssh).validate_all_apps_status(self.STABLE_APP_STATUSES, self.ROOK_CEPH_APP_TIMEOUT_IN_SECONDS, 15)
            lock_keywords.lock_host(self.SECOND_CONTROLLER_NAME)
            try:
                controllerfs_keywords.system_host_controllerfs_add("ceph", size_in_gib)
            except BaseException:
                # Never leave controller-1 locked because the filesystem could not be added.
                self.unlock_second_controller(subcloud_ssh)
                raise

        # Locking controller-1 makes sysinv reapply applications such as cert-manager. Their new pods cannot be scheduled with one
        # controller, so the apply never ends and the unlock is refused. The unlock aborts such an apply, and is retried.
        aborted_applications = self.unlock_second_controller(subcloud_ssh)
        self.validate_controllers_operational(subcloud_ssh)

        # An aborted application is 'apply-failed', which the final health check reports, so it is applied again now that both
        # controllers are up. rook-ceph is reapplied last, because it needs the floating monitor.
        for application_name in aborted_applications:
            if application_name != self.ROOK_CEPH_APP_NAME:
                self.reapply_application(subcloud_ssh, application_name)
        self.reapply_application(subcloud_ssh, self.ROOK_CEPH_APP_NAME)

    def unlock_second_controller(self, subcloud_ssh: SSHConnection) -> List[str]:
        """Unlock controller-1, aborting an application apply that blocks the unlock.

        The unlock is refused while an application is being applied. After the lock of controller-1, sysinv reapplies applications
        whose configuration changed (for example cert-manager), and with one controller their pods stay pending, so the apply does
        not end by itself. Each attempt waits UNLOCK_ATTEMPT_TIMEOUT_IN_SECONDS for a normal apply to finish. If the unlock is still
        refused, the applications that are still applying are aborted and the unlock is tried again, until
        UNLOCK_TOTAL_TIMEOUT_IN_SECONDS has passed. An aborted application is left 'apply-failed' and can be applied again.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.

        Returns:
            List[str]: Names of the applications that were aborted. The caller applies them again once both controllers are up.

        Raises:
            KeywordException: If the unlock is still refused after the total timeout, or fails with the host no longer locked.
        """
        lock_keywords = SystemHostLockKeywords(subcloud_ssh)
        end_time = time.time() + self.UNLOCK_TOTAL_TIMEOUT_IN_SECONDS
        aborted_applications: List[str] = []
        last_error = None
        while time.time() < end_time:
            try:
                lock_keywords.unlock_host_without_alarm_check(self.SECOND_CONTROLLER_NAME, unlock_accepted_timeout=self.UNLOCK_ATTEMPT_TIMEOUT_IN_SECONDS)
                return aborted_applications
            except KeywordException as error:
                if not lock_keywords.is_host_locked(self.SECOND_CONTROLLER_NAME):
                    # The unlock was accepted and failed later, so it is not a refusal that an abort can fix.
                    raise
                last_error = error
                get_logger().log_info(f"The unlock of {self.SECOND_CONTROLLER_NAME} was refused: {error}. Aborting the applications that are still applying.")
                aborted_applications.extend(name for name in self.abort_applying_apps(subcloud_ssh) if name not in aborted_applications)
        raise KeywordException(f"The unlock of {self.SECOND_CONTROLLER_NAME} was still refused after {self.UNLOCK_TOTAL_TIMEOUT_IN_SECONDS} seconds: {last_error}")

    def abort_applying_apps(self, subcloud_ssh: SSHConnection) -> List[str]:
        """Abort the applications that are being applied, and wait until they leave that state.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.

        Returns:
            List[str]: Names of the applications that were aborted.
        """
        application_list_keywords = SystemApplicationListKeywords(subcloud_ssh)
        applying = [application.get_application() for application in application_list_keywords.get_system_application_list().get_applications() if application.get_status() == SystemApplicationStatusEnum.APPLYING.value]
        for application_name in applying:
            get_logger().log_info(f"Aborting the apply of '{application_name}' so that controller-1 can be unlocked")
            SystemApplicationAbortKeywords(subcloud_ssh).system_application_abort(application_name)
        for application_name in applying:
            application_list_keywords.validate_app_status_in_list(application_name, [SystemApplicationStatusEnum.APPLY_FAILED.value, SystemApplicationStatusEnum.APPLIED.value], self.ABORT_APP_TIMEOUT_IN_SECONDS, 10)
        return applying

    def reapply_application(self, subcloud_ssh: SSHConnection, application_name: str) -> None:
        """Reapply an application until it is applied, retrying a failed apply.

        The apply that starts by itself when controller-1 is unlocked runs before the floating monitor and the second monitor
        exist, so it can time out and leave rook-ceph in 'apply-failed'. An application aborted to let controller-1 unlock is also
        left 'apply-failed'. That state is not final: the application is reapplied, up to APPLY_ATTEMPTS times, and the keyword
        fails only if the last attempt also fails.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
            application_name (str): Name of the application, such as rook-ceph or cert-manager.
        """
        application_list_keywords = SystemApplicationListKeywords(subcloud_ssh)
        last_error = None
        for attempt in range(1, self.APPLY_ATTEMPTS + 1):
            # Let an apply that is already running finish. A failed one is not a reason to stop: it is reapplied below.
            application_list_keywords.validate_app_status_in_list(application_name, ["applied", "apply-failed"], self.ROOK_CEPH_APP_TIMEOUT_IN_SECONDS, 15)
            try:
                SystemApplicationApplyKeywords(subcloud_ssh).system_application_apply(application_name, timeout=self.ROOK_CEPH_APP_TIMEOUT_IN_SECONDS, polling_sleep_time=15)
                return
            except Exception as error:  # noqa: BLE001 - a failed apply is retried
                last_error = error
                get_logger().log_info(f"Reapply of {application_name} failed (attempt {attempt} of {self.APPLY_ATTEMPTS}): {error}")
        raise KeywordException(f"The {application_name} application could not be reapplied after {self.APPLY_ATTEMPTS} attempts: {last_error}")

    def remove_stale_host_keys(self, subcloud_name: str) -> None:
        """Remove the ssh host keys stored on the system controller for a subcloud.

        The migration playbook runs on the system controller and connects to the subcloud over ssh by name. A subcloud that was
        deleted and deployed again gets new host keys, and ssh refuses to connect while the old ones are stored in the
        sysadmin known_hosts file ("REMOTE HOST IDENTIFICATION HAS CHANGED"). The first run adds the keys, so a second run fails.
        'ssh-keygen -R' removes every stored key of the name and keeps a known_hosts.old copy. It is not an error if there is none.

        Args:
            subcloud_name (str): Name of the subcloud, as used by the playbook inventory.
        """
        get_logger().log_info(f"Removing the stored ssh host keys of '{subcloud_name}' on the system controller")
        self.ssh_connection.send(f"ssh-keygen -R {shlex.quote(subcloud_name)}")

    def validate_subcloud_healthy(self, subcloud_ssh: SSHConnection) -> None:
        """Validate the cluster health of a subcloud that was just built, deployed, migrated or restored.

        dcmanager reports such a subcloud as complete while its applications, such as rook-ceph, are still being applied,
        and the alarm for that apply (750.004) can come and go for a while. The standard health check waits for the
        health-query for only 10 minutes, which is not always enough. So the health-query is awaited first with a longer
        timeout, then the standard cluster health check runs.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
        """
        health_keywords = HealthKeywords(subcloud_ssh)
        health_keywords.validate_system_health(timeout=self.SETTLE_HEALTH_TIMEOUT_IN_SECONDS)
        health_keywords.validate_healty_cluster()

    def validate_system_mode(self, subcloud_ssh: SSHConnection, expected_system_mode: str) -> None:
        """Validate the system mode reported by 'system show' on a subcloud.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
            expected_system_mode (str): Expected system mode, "simplex" or "duplex".
        """
        system_mode = SystemShowKeywords(subcloud_ssh).system_show().get_system_show_object().get_system_mode()
        validate_equals(system_mode, expected_system_mode, f"The subcloud system mode is '{expected_system_mode}'")

    def get_controllers_not_operational(self, subcloud_ssh: SSHConnection) -> List[str]:
        """Get the controllers of a subcloud that are not 'unlocked/enabled/available'.

        A controller that is missing from 'system host-list' is reported as 'absent'.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.

        Returns:
            List[str]: One entry per controller that is not operational, such as
            "controller-1 (locked/disabled/offline)". Empty if both controllers are operational.
        """
        host_list = SystemHostListKeywords(subcloud_ssh).get_system_host_list()
        host_names = host_list.get_host_names()
        problems = []
        for controller_name in self.CONTROLLER_NAMES:
            if controller_name not in host_names:
                problems.append(f"{controller_name} (absent)")
                continue
            host = host_list.get_host(controller_name)
            state = f"{host.get_administrative()}/{host.get_operational()}/{host.get_availability()}"
            if state != self.OPERATIONAL_HOST_STATE:
                problems.append(f"{controller_name} ({state})")
        return problems

    def validate_controllers_operational(self, subcloud_ssh: SSHConnection, timeout: int = 1800, polling_sleep_time: int = 30) -> None:
        """Validate that controller-0 and controller-1 of a subcloud reach 'unlocked/enabled/available'.

        Args:
            subcloud_ssh (SSHConnection): SSH connection to the subcloud.
            timeout (int): Seconds to wait for both controllers. Defaults to 1800.
            polling_sleep_time (int): Seconds between checks. Defaults to 30.
        """
        validate_equals_with_retry(
            lambda: self.get_controllers_not_operational(subcloud_ssh),
            [],
            "controller-0 and controller-1 are unlocked/enabled/available",
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )
