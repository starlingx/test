"""Keywords for the lifecycle of the reloader application: upload, apply, remove and delete."""

import os

from pytest import FixtureRequest

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import fail, validate_equals
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.applications.reloader.object.reloader_run_state import ReloaderRunState
from keywords.cloud_platform.applications.reloader.reloader_helm_package_keywords import ReloaderHelmPackageKeywords
from keywords.cloud_platform.applications.reloader.reloader_state_keywords import ReloaderStateKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_delete_input import SystemApplicationDeleteInput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.object.system_application_upload_input import SystemApplicationUploadInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.cloud_platform.upgrade.application_health_keywords import ApplicationHealthKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords


class ReloaderLifecycleKeywords(BaseKeyword):
    """Install and remove the reloader application with the normal application commands."""

    APP_NAME = "reloader"
    # Optional input: the path of the tarball under test on the controller.
    TARBALL_ENVIRONMENT_VARIABLE = "RELOADER_TARBALL_PATH"
    PODS_HEALTHY_TIMEOUT_SECONDS = 900
    # Upper bounds of poll loops, assumptions: none of these was measured for this application.
    UPLOAD_TIMEOUT_SECONDS = 600
    APPLY_TIMEOUT_SECONDS = 900
    REMOVE_TIMEOUT_SECONDS = 300
    NAMESPACE_GONE_TIMEOUT_SECONDS = 300
    NAMESPACE_GONE_INTERVAL_SECONDS = 10

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.application_list = SystemApplicationListKeywords(ssh_connection)

    def upload_and_apply(self, tarball_path: str) -> None:
        """Upload the tarball and apply the application, validating each status.

        Args:
            tarball_path (str): the tarball on the controller.
        """
        get_logger().log_info(f"Uploading {self.APP_NAME} from {tarball_path}")
        upload_input = SystemApplicationUploadInput()
        upload_input.set_app_name(self.APP_NAME)
        upload_input.set_tar_file_path(tarball_path)
        upload_input.set_timeout_in_seconds(self.UPLOAD_TIMEOUT_SECONDS)
        SystemApplicationUploadKeywords(self.ssh_connection).system_application_upload(upload_input)
        self.application_list.validate_app_status(self.APP_NAME, SystemApplicationStatusEnum.UPLOADED.value)

        get_logger().log_info(f"Applying {self.APP_NAME}")
        SystemApplicationApplyKeywords(self.ssh_connection).system_application_apply(self.APP_NAME, timeout=self.APPLY_TIMEOUT_SECONDS)
        self.application_list.validate_app_status(self.APP_NAME, SystemApplicationStatusEnum.APPLIED.value)

    def remove(self) -> None:
        """Remove the application and wait for the uploaded status."""
        remove_input = SystemApplicationRemoveInput()
        remove_input.set_app_name(self.APP_NAME)
        remove_input.set_timeout_in_seconds(self.REMOVE_TIMEOUT_SECONDS)
        SystemApplicationRemoveKeywords(self.ssh_connection).system_application_remove(remove_input)
        self.application_list.validate_app_status(self.APP_NAME, SystemApplicationStatusEnum.UPLOADED.value, timeout=self.REMOVE_TIMEOUT_SECONDS)

    def delete(self) -> None:
        """Delete the application."""
        delete_input = SystemApplicationDeleteInput()
        delete_input.set_app_name(self.APP_NAME)
        SystemApplicationDeleteKeywords(self.ssh_connection).get_system_application_delete(delete_input)

    def ensure_installed(self, run_state: ReloaderRunState) -> str:
        """Install the application when it is absent and return the tarball under test.

        The tarball is the one in the helm directory (the highest version when there are several),
        or the path in the optional environment variable. The case FAILS with a BLOCKED message when the
        application is present but not applied, or when the installed version is not the tarball's, so the run never validates a build it was not asked to.

        Args:
            run_state (ReloaderRunState): the run; it is marked as having installed the application before the upload, so a failed install is cleaned up.

        Returns:
            str: the tarball path on the controller.
        """
        package = ReloaderHelmPackageKeywords(self.ssh_connection)
        tarball_path = package.get_tarball_path(os.environ.get(self.TARBALL_ENVIRONMENT_VARIABLE))
        application_state = self.application_list.get_application_state(self.APP_NAME)
        if application_state is not None:
            _, application_status = application_state
            if application_status != SystemApplicationStatusEnum.APPLIED.value:
                self.fail_blocked(f"the {self.APP_NAME} application is present with status '{application_status}', not applied")
            get_logger().log_info(f"The {self.APP_NAME} application is already present; upload and apply are not exercised")
        else:
            run_state.set_installed_by_run(True)
            self.upload_and_apply(tarball_path)
        health = ApplicationHealthKeywords(self.ssh_connection)
        installed_version = health.get_app_version(self.APP_NAME)
        if installed_version != package.get_version_from_path(tarball_path):
            self.fail_blocked(f"the installed application version '{installed_version}' is not the tarball under test '{tarball_path}'")
        health.wait_for_pods_present_and_healthy(ReloaderStateKeywords.NAMESPACE, timeout=self.PODS_HEALTHY_TIMEOUT_SECONDS)
        return tarball_path

    @staticmethod
    def start_run(request: FixtureRequest) -> ReloaderRunState:
        """Record whether the application existed before the run and remove it at the end if the run installed it.

        The finalizer is registered before anything is created. It sends nothing to the lab when a
        recovery failed (the run is not recovered). After the removal it waits for the application namespace to
        be gone, and fails when it is not, so a namespace stuck in Terminating fails the test that left it.

        Args:
            request (FixtureRequest): the pytest request of the test.

        Returns:
            ReloaderRunState: the run, which the cleanup reads.
        """
        ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
        run_state = ReloaderRunState(SystemApplicationListKeywords(ssh_connection).is_app_present(ReloaderLifecycleKeywords.APP_NAME))
        get_logger().log_setup_step(f"The {ReloaderLifecycleKeywords.APP_NAME} application existed before the run: {run_state.did_exist_before()}")

        def remove_application_installed_by_run() -> None:
            """Remove and delete the application when this run installed it and the lab is recovered."""
            if run_state.is_installed_by_run() and run_state.is_recovered():
                get_logger().log_teardown_step(f"Remove the {ReloaderLifecycleKeywords.APP_NAME} application installed by this run")
                active_ssh = LabConnectionKeywords().get_active_controller_ssh()
                SystemApplicationRemoveKeywords(active_ssh).cleanup_app_if_present(ReloaderLifecycleKeywords.APP_NAME)
                namespace_gone = KubectlGetNamespacesKeywords(active_ssh).wait_for_namespace_deleted(ReloaderStateKeywords.NAMESPACE, timeout=ReloaderLifecycleKeywords.NAMESPACE_GONE_TIMEOUT_SECONDS, interval=ReloaderLifecycleKeywords.NAMESPACE_GONE_INTERVAL_SECONDS)
                run_state.set_installed_by_run(False)
                validate_equals(namespace_gone, True, "the application namespace must be gone after the removal")

        request.addfinalizer(remove_application_installed_by_run)
        return run_state

    @staticmethod
    def fail_blocked(reason: str) -> None:
        """Fail the case with a message that starts with BLOCKED and names the cause.

        Args:
            reason (str): why the case cannot give a valid result, and what to ask for.
        """
        fail(f"BLOCKED: {reason}")
