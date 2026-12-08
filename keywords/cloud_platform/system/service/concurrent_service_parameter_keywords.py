from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.threading.thread_manager import ThreadManager
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.service.objects.system_service_parameter_object import SystemServiceParameterObject
from keywords.cloud_platform.system.service.system_service_parameter_keywords import SystemServiceParameterKeywords

THREADS_TIMEOUT_SECONDS = 600


class ConcurrentServiceParameterKeywords(BaseKeyword):
    """Keywords that modify several service parameters at the same time."""

    def modify_parameters_concurrently(self, ssh_connections: list[SSHConnection], parameters: list[SystemServiceParameterObject]) -> None:
        """Modify several existing service parameters in parallel, one SSH connection per parameter.

        Each parameter is modified to the value held in its 'value' field. The changes are stored
        only (no 'service-parameter-apply'). An exception in any thread is re-raised after all
        threads finished.

        Args:
            ssh_connections (list[SSHConnection]): One independent SSH connection per parameter, in the same order as parameters.
            parameters (list[SystemServiceParameterObject]): Parameters to modify; service, section, name and value must be set.

        Raises:
            ValueError: If the number of connections differs from the number of parameters.
        """
        if len(ssh_connections) != len(parameters):
            raise ValueError(f"Expected one SSH connection per parameter, got {len(ssh_connections)} connections for {len(parameters)} parameters")

        thread_manager = ThreadManager(num_threads=len(parameters), timeout=THREADS_TIMEOUT_SECONDS)
        for ssh_connection, parameter in zip(ssh_connections, parameters):
            get_logger().log_info(f"Modifying {parameter.get_service()}/{parameter.get_section()}/{parameter.get_name()} to '{parameter.get_value()}'")
            service_parameter_keywords = SystemServiceParameterKeywords(ssh_connection)
            thread_manager.start_thread(f"modify-{parameter.get_name()}", service_parameter_keywords.modify_service_parameter, parameter.get_service(), parameter.get_section(), parameter.get_name(), parameter.get_value())
        thread_manager.join_all_threads()
