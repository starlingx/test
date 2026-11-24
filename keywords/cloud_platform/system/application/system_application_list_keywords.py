from typing import Any, List, Sequence

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry, validate_list_contains_with_retry, validate_str_contains
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.application.object.system_application_list_output import SystemApplicationListOutput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum


class SystemApplicationListKeywords(BaseKeyword):
    """
    Class for System application list keywords.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor

        Args:
            ssh_connection (SSHConnection): ssh object

        """
        self.ssh_connection = ssh_connection

    def get_system_application_list(self) -> SystemApplicationListOutput:
        """
        Gets a SystemApplicationOutput object related to the execution of the 'system application-list' command.

        Args: None

        Returns:
             SystemApplicationListOutput: an instance of the SystemApplicationOutput object representing the
             applications on the host, as a result of the execution of the 'system application-list' command.
        """
        output = self.ssh_connection.send(source_openrc("system application-list"))
        self.validate_success_return_code(self.ssh_connection)
        system_application_list_output = SystemApplicationListOutput(output)

        return system_application_list_output

    def validate_app_status(self, application_name: str, status: str, timeout: int = 300, polling_sleep_time: int = 5, failure_values: Sequence[Any] = ()):
        """This function will validate that the application specified reaches the desired status.

        Args:
            application_name (str): Name of the application that we are waiting for.
            status (str): Status in which we want to wait for the application to reach.
            timeout (int): Timeout in seconds
            polling_sleep_time (int): wait time in seconds before the next attempt when unsuccessful validation
            failure_values (Sequence[Any]): Values that cause immediate ValidationFailureError (fail-fast).
                Must be a sequence (list, tuple, set). Single value: ['failed'] or ('failed',).
                Multiple values: ['error', 'failed'] or ('error', 'failed'). Do not pass a plain string.

        Returns: None

        """

        def get_app_status():
            system_applications = self.get_system_application_list()
            application_status = system_applications.get_application(application_name).get_status()
            return application_status

        message = f"Application {application_name}'s status is {status}"
        validate_equals_with_retry(get_app_status, status, message, timeout, polling_sleep_time, failure_values)

    def validate_app_status_in_list(self, application_name: str, status: List[str], timeout: int = 3600, polling_sleep_time: int = 30) -> str:
        """This function will validate that the application specified reaches the desired status.

        Args:
            application_name (str): Name of the application that we are waiting for.
            status (List[str]): Status in which we want to wait for the application to reach.
            timeout (int): Timeout in seconds
            polling_sleep_time (int): wait time in seconds before the next attempt when unsuccessful validation

        Returns:
            str: observed_status of the application

        """

        def get_app_status():
            system_applications = self.get_system_application_list()
            application_status = system_applications.get_application(application_name).get_status()
            return application_status

        message = f"Application {application_name}'s status is in {status}"
        observed_status = validate_list_contains_with_retry(get_app_status, status, message, timeout, polling_sleep_time)
        return observed_status

    def is_app_present(self, application_name: str) -> bool:
        """This function will validate that the application is present in application list.

        Args:
            application_name (str): Name of the application that we want to check.

        Returns:
            bool: True if application is found in list else False
        """
        try:
            system_applications = self.get_system_application_list()
            application_status = system_applications.get_application(application_name).get_status()
            get_logger().log_info(f"{application_name} is present. Status is {application_status}")
            return True

        except KeywordException:
            get_logger().log_info(f"{application_name} is not found.")
            return False

    def validate_all_apps_status(self, expected_statuses: List[str], timeout: int = 0, polling_sleep_time: int = 30) -> bool:
        """Validates that all apps are in one of the expected statuses, with optional retry.

        Polls until every application is in one of expected_statuses or until timeout.
        Useful for waiting on applications to finish transitioning before performing
        operations such as host-lock that are rejected while an app is in transition.

        Args:
            expected_statuses (List[str]): list of expected statuses ex. ['applied', 'uploaded']
            timeout (int): Maximum time in seconds to wait for all apps to reach an expected status.
                Default 0 means a single check with no retry (preserves legacy behaviour).
            polling_sleep_time (int): Seconds between polls when retrying.

        Returns:
            bool: True if all applications are in one of the expected statuses.

        Raises:
            TimeoutError: If the timeout elapses before all applications reach an expected status.
        """

        def check_all_in_expected() -> bool:
            apps = self.get_system_application_list().get_applications()
            not_in_expected = list(filter(lambda app: app.get_status() not in expected_statuses, apps))
            if len(not_in_expected) == 0:
                return True
            for app in not_in_expected:
                get_logger().log_info(f"Application {app.get_application()} is in status {app.get_status()}")
            return False

        description = f"All applications are in one of {expected_statuses}"
        return validate_equals_with_retry(
            function_to_execute=check_all_in_expected,
            expected_value=True,
            validation_description=description,
            timeout=timeout,
            polling_sleep_time=polling_sleep_time,
        )

    def is_applied_or_applyfailed_or_removefailed(self, app_name: str) -> bool:
        """Verifies if the application has already been applied or apply-failed or remove-failed.

        This function can be used in app cleanup functions, where application-remove is run.
        applied, apply-failed, remove-failed are the 3 end states where application can be removed.

        Args:
            app_name (str): a string representing the name of the application.

        Returns:
            bool: True if the application named 'app_name' has already been applied or apply-failed or remove-failed; False otherwise.
        """
        if self.get_system_application_list().is_in_application_list(app_name):
            application = self.get_system_application_list().get_application(app_name)
            return application.get_status() == SystemApplicationStatusEnum.APPLIED.value or application.get_status() == SystemApplicationStatusEnum.APPLY_FAILED.value or application.get_status() == SystemApplicationStatusEnum.REMOVE_FAILED.value
        return False

    def validate_app_version(self, application_name: str, version: str):
        """This function will validate that the application specified reaches the desired version.

        Args:
            application_name (str): Name of the application that we are waiting for.
            version (str): Version in which we expect the application to be.

        Returns: None

        """
        system_applications = self.get_system_application_list()
        application_version = system_applications.get_application(application_name).get_version()

        message = f"Application {application_name}'s version is {version}"
        validate_str_contains(application_version, version, message)

    def get_application_state(self, application_name: str) -> tuple[str, str] | None:
        """Read version/status from one checked inventory snapshot.

        CLI/parser failures propagate; only a successful list can establish absence.

        Args:
            application_name (str): Exact application name.

        Returns:
            tuple[str, str] | None: Version/status, or confirmed absence.
        """
        applications = self.get_system_application_list()
        if not applications.application_exists(application_name):
            return None
        application = applications.get_application(application_name)
        return application.get_version(), application.get_status()

    def get_app_status(self, application_name: str) -> str:
        """Return the current status of an application, or an empty string if it is not present.

        Args:
            application_name (str): Name of the application.

        Returns:
            str: The application's status (for example 'applied', 'upload-failed'), or '' when
                the application is not in the application list.
        """
        application_list = self.get_system_application_list()
        if not application_list.is_in_application_list(application_name):
            return ""
        return application_list.get_application(application_name).get_status()

    def is_app_in_failed_state(self, application_name: str) -> bool:
        """Return True when an application is in an upload/apply/remove failed state.

        A failed application must be force-removed before it can be re-uploaded or
        re-applied cleanly; callers use this to decide whether to clean up first.

        Args:
            application_name (str): Name of the application.

        Returns:
            bool: True if the application's status is upload-failed, apply-failed or
                remove-failed; False otherwise (including when it is not present).
        """
        failed_states = (
            SystemApplicationStatusEnum.UPLOAD_FAILED.value,
            SystemApplicationStatusEnum.APPLY_FAILED.value,
            SystemApplicationStatusEnum.REMOVE_FAILED.value,
        )
        return self.get_app_status(application_name) in failed_states

    def get_applied_app_names(self) -> list[str]:
        """Get the names of all applications currently in the applied state.

        Returns:
            list[str]: Names of the applied applications.
        """
        applications = self.get_system_application_list().get_applications()
        return [application.get_application() for application in applications if application.get_status() == SystemApplicationStatusEnum.APPLIED.value]
