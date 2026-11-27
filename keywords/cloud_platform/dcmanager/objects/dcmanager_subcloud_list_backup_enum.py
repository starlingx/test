from enum import Enum


class DcManagerSubcloudListBackupEnum(Enum):
    """Possible values of the 'backup status' column of 'dcmanager subcloud list'."""

    NONE = "None"  # No recent backup was performed.
    COMPLETE_LOCAL = "complete-local"  # The backup process completed successfully locally.
    COMPLETE_CENTRAL = "complete-central"  # The backup process completed successfully on central cloud.
    FAILED = "backup-failed"  # The backup process failed.
    IN_PROGRESS = "backup-in-progress"  # The backup process is currently ongoing.
    UNKNOWN = "unknown"  # A backup was made and removed.
    DELETE_FAILED = "delete-failed"  # The deletion of a backup failed.
