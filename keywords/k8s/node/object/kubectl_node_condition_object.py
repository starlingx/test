"""Kubernetes Node condition object representation."""

from datetime import datetime
from typing import Optional


class KubectlNodeConditionObject:
    """Represents one entry of a Node's status.conditions list."""

    def __init__(self) -> None:
        """Initialize an empty KubectlNodeConditionObject."""
        self.condition_type = ""
        self.status = ""
        self.reason: Optional[str] = None
        self.message: Optional[str] = None
        self.last_heartbeat_time: Optional[datetime] = None
        self.last_transition_time: Optional[datetime] = None

    def get_type(self) -> str:
        """Get the condition type.

        Returns:
            str: Condition type (e.g. 'Ready', 'MemoryPressure').
        """
        return self.condition_type

    def set_type(self, condition_type: str) -> None:
        """Set the condition type.

        Args:
            condition_type (str): Condition type.
        """
        self.condition_type = condition_type

    def get_status(self) -> str:
        """Get the condition status.

        Returns:
            str: 'True', 'False' or 'Unknown'.
        """
        return self.status

    def set_status(self, status: str) -> None:
        """Set the condition status.

        Args:
            status (str): Condition status.
        """
        self.status = status

    def get_reason(self) -> Optional[str]:
        """Get the condition reason.

        Returns:
            Optional[str]: Machine-readable reason, or None when not set.
        """
        return self.reason

    def set_reason(self, reason: Optional[str]) -> None:
        """Set the condition reason.

        Args:
            reason (Optional[str]): Condition reason.
        """
        self.reason = reason

    def get_message(self) -> Optional[str]:
        """Get the condition message.

        Returns:
            Optional[str]: Human-readable message, or None when not set.
        """
        return self.message

    def set_message(self, message: Optional[str]) -> None:
        """Set the condition message.

        Args:
            message (Optional[str]): Condition message.
        """
        self.message = message

    def get_last_heartbeat_time(self) -> Optional[datetime]:
        """Get the time the condition was last reported.

        Returns:
            Optional[datetime]: Timezone-aware UTC time, or None when not set.
        """
        return self.last_heartbeat_time

    def set_last_heartbeat_time(self, last_heartbeat_time: Optional[datetime]) -> None:
        """Set the time the condition was last reported.

        Args:
            last_heartbeat_time (Optional[datetime]): Timezone-aware UTC time.
        """
        self.last_heartbeat_time = last_heartbeat_time

    def get_last_transition_time(self) -> Optional[datetime]:
        """Get the time the condition last changed status.

        Returns:
            Optional[datetime]: Timezone-aware UTC time, or None when not set.
        """
        return self.last_transition_time

    def set_last_transition_time(self, last_transition_time: Optional[datetime]) -> None:
        """Set the time the condition last changed status.

        Args:
            last_transition_time (Optional[datetime]): Timezone-aware UTC time.
        """
        self.last_transition_time = last_transition_time

    def get_heartbeat_age_seconds(self, now: datetime) -> Optional[float]:
        """Get how long ago the condition was last reported.

        Args:
            now (datetime): Timezone-aware reference time, normally the current UTC time.

        Returns:
            Optional[float]: Seconds since the last heartbeat, or None when the
                condition carries no heartbeat time.
        """
        if self.last_heartbeat_time is None:
            return None
        return (now - self.last_heartbeat_time).total_seconds()

    def __str__(self) -> str:
        """Return string representation.

        Returns:
            str: Human-readable representation.
        """
        return f"KubectlNodeConditionObject(type={self.condition_type}, status={self.status}, reason={self.reason}, last_heartbeat_time={self.last_heartbeat_time})"
