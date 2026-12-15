import time
from typing import List, Optional

from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.dcmanager.objects.subcloud_post_restore_stage_enum import SubcloudPostRestoreStageEnum


class SubcloudPostRestoreStateObject:
    """Tracks one subcloud through the post-restore stages."""

    def __init__(self, subcloud_name: str, ssh_connection: SSHConnection, reinstall_hosts: List[str]):
        """Constructor.

        Args:
            subcloud_name (str): Name of the subcloud.
            ssh_connection (SSHConnection): SSH connection to the subcloud's active controller.
            reinstall_hosts (List[str]): Hosts to reinstall. Empty when no host needs a reinstall.
        """
        self.subcloud_name = subcloud_name
        self.ssh_connection = ssh_connection
        self.reinstall_hosts = reinstall_hosts
        self.stage: Optional[SubcloudPostRestoreStageEnum] = None
        self.stage_start_time = time.time()
        self.failure_reason: Optional[str] = None

    def get_subcloud_name(self) -> str:
        """Get the subcloud name.

        Returns:
            str: Subcloud name.
        """
        return self.subcloud_name

    def get_ssh_connection(self) -> SSHConnection:
        """Get the SSH connection to the subcloud.

        Returns:
            SSHConnection: SSH connection to the subcloud's active controller.
        """
        return self.ssh_connection

    def get_reinstall_hosts(self) -> List[str]:
        """Get the hosts to reinstall.

        Returns:
            List[str]: Host names to reinstall.
        """
        return self.reinstall_hosts

    def get_stage(self) -> Optional[SubcloudPostRestoreStageEnum]:
        """Get the current stage.

        Returns:
            Optional[SubcloudPostRestoreStageEnum]: Current stage, or None before the first stage.
        """
        return self.stage

    def set_stage(self, stage: SubcloudPostRestoreStageEnum) -> None:
        """Move to a new stage and restart the stage timer.

        Args:
            stage (SubcloudPostRestoreStageEnum): New stage.
        """
        self.stage = stage
        self.stage_start_time = time.time()

    def get_stage_elapsed_seconds(self) -> float:
        """Get the seconds spent in the current stage.

        Returns:
            float: Seconds since the current stage started.
        """
        return time.time() - self.stage_start_time

    def get_failure_reason(self) -> Optional[str]:
        """Get the failure reason.

        Returns:
            Optional[str]: Why the subcloud failed, or None if it has not failed.
        """
        return self.failure_reason

    def set_failed(self, failure_reason: str) -> None:
        """Mark the subcloud as failed.

        Args:
            failure_reason (str): Why the subcloud failed.
        """
        self.failure_reason = failure_reason
        self.set_stage(SubcloudPostRestoreStageEnum.FAILED)

    def is_finished(self) -> bool:
        """Check whether the subcloud reached a terminal stage.

        Returns:
            bool: True if the subcloud is complete or failed.
        """
        return self.stage in (SubcloudPostRestoreStageEnum.COMPLETE, SubcloudPostRestoreStageEnum.FAILED)

    def __str__(self) -> str:
        """Readable summary of the subcloud's progress.

        Returns:
            str: Subcloud name, stage, and failure reason if any.
        """
        stage = self.stage.value if self.stage else "not-started"
        reason = f" ({self.failure_reason})" if self.failure_reason else ""
        return f"{self.subcloud_name}: {stage}{reason}"
