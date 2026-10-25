from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords


class SystemHostControllerHealthKeywords(BaseKeyword):
    """
    Keywords for checking the health of the controllers.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): the ssh connection to the active controller
        """
        self.ssh_connection = ssh_connection

    def validate_controllers_healthy(self) -> None:
        """
        Validates that every controller is unlocked, enabled and available.

        A test that takes one controller or one of its services down needs both controllers healthy first,
        otherwise it could leave a service group with no member at all.
        """
        for controller in SystemHostListKeywords(self.ssh_connection).get_controllers():
            host_state = f"{controller.get_administrative()}/{controller.get_operational()}/{controller.get_availability()}"
            get_logger().log_info(f"Precondition check - {controller.get_host_name()} is {host_state}")
            validate_equals(controller.is_host_healthy(), True, f"Validate that {controller.get_host_name()} is unlocked, enabled and available, it is {host_state}")
