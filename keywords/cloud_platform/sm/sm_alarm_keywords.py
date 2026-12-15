from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.fault_management.alarms.alarm_list_keywords import AlarmListKeywords


class SMAlarmKeywords(BaseKeyword):
    """Keywords for the alarms that the service manager raises."""

    SERVICE_MANAGEMENT_ALARM_PREFIX = "400."

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.alarm_list_keywords = AlarmListKeywords(ssh_connection)

    def get_service_management_alarm_ids(self) -> list[str]:
        """Get the ids of the service management alarms that are raised (400.xxx).

        Returns:
            list[str]: Alarm ids; empty when none is raised.
        """
        alarm_ids = self.alarm_list_keywords.get_alarm_list().alarms_id()
        return [alarm_id for alarm_id in alarm_ids if alarm_id.startswith(self.SERVICE_MANAGEMENT_ALARM_PREFIX)]
