import datetime
from typing import Optional


class DorRecoveryHostObject:
    """Dead Office Recovery (DOR) results of one host, taken from mtcAgent.log."""

    def __init__(self, host_name: str, power_off_time: datetime.datetime):
        """Constructor.

        Args:
            host_name (str): Name of the host.
            power_off_time (datetime.datetime): Time the hosts were powered off, on the controller clock.
        """
        self.host_name = host_name
        self.power_off_time = power_off_time
        self.dor_statuses: list[str] = []
        self.recovery_seconds: Optional[int] = None
        self.available_time: Optional[datetime.datetime] = None

    def get_host_name(self) -> str:
        """Get the host name.

        Returns:
            str: Name of the host.
        """
        return self.host_name

    def get_power_off_time(self) -> datetime.datetime:
        """Get the power-off time.

        Returns:
            datetime.datetime: Power-off time on the controller clock.
        """
        return self.power_off_time

    def get_dor_statuses(self) -> list[str]:
        """Get the states reported by every DOR record logged after the power-off, oldest first.

        Returns:
            list[str]: States such as ACTIVE, ENABLED, FAILED or DEGRADED.
        """
        return self.dor_statuses

    def add_dor_status(self, dor_status: str) -> None:
        """Add the state reported by a DOR record.

        Args:
            dor_status (str): State reported by the record (ACTIVE, ENABLED, FAILED or DEGRADED).
        """
        self.dor_statuses.append(dor_status)

    def get_recovery_seconds(self) -> Optional[int]:
        """Get the recovery time reported by mtce in the first DOR record after the power-off.

        Returns:
            Optional[int]: Seconds taken from the "( N secs)" value, or None if there is no DOR record.
        """
        return self.recovery_seconds

    def set_recovery_seconds(self, recovery_seconds: int) -> None:
        """Set the recovery time.

        Args:
            recovery_seconds (int): Seconds taken from the "( N secs)" value of the first DOR record.
        """
        self.recovery_seconds = recovery_seconds

    def get_available_time(self) -> Optional[datetime.datetime]:
        """Get the time of the last "available" line after the power-off.

        Returns:
            Optional[datetime.datetime]: The time, or None if no such line was logged.
        """
        return self.available_time

    def set_available_time(self, available_time: datetime.datetime) -> None:
        """Set the time of the last "available" line after the power-off.

        Args:
            available_time (datetime.datetime): Time logged by mtcAgent.
        """
        self.available_time = available_time

    def has_dor_record(self) -> bool:
        """Check whether a DOR record was logged after the power-off.

        Returns:
            bool: True if at least one DOR record exists.
        """
        return len(self.dor_statuses) > 0

    def has_failed_record(self) -> bool:
        """Check whether any DOR record reports FAILED, which means the host rebooted a second time.

        Returns:
            bool: True if a FAILED record exists.
        """
        return "FAILED" in self.dor_statuses

    def has_available_record(self) -> bool:
        """Check whether an "available" line was logged after the power-off.

        Returns:
            bool: True if the line exists.
        """
        return self.available_time is not None

    def get_power_off_to_available_seconds(self) -> Optional[float]:
        """Get the time from power-off to the last "available" line.

        Returns:
            Optional[float]: Seconds, or None if no such line was logged.
        """
        if self.available_time is None:
            return None
        return (self.available_time - self.power_off_time).total_seconds()

    def __str__(self) -> str:
        """Get a readable description of the host results.

        Returns:
            str: Host name, DOR states and times.
        """
        return f"{self.host_name}: dor_statuses={self.dor_statuses}, recovery_seconds={self.recovery_seconds}, " f"power_off_to_available_seconds={self.get_power_off_to_available_seconds()}"
