from enum import Enum


class DcManagerSubcloudListDeployEnum(Enum):
    """Possible values of the 'deploy status' column of 'dcmanager subcloud list'."""

    COMPLETE = "complete"  # The deployment process finished successfully.
    DEPLOYING = "deploying"  # The deployment process is currently ongoing.
    FAILED = "failed"  # The deployment process failed.
    RE_DEPLOYING = "re-deploying"  # The subcloud is undergoing a redeployment process.
    RESTORE_FAILED = "restore-failed"  # The restore from backup failed.
    REHOME_FAILED = "rehome-failed"  # The rehome to another system controller failed.
    ENROLL_FAILED = "enroll-failed"  # The enrollment of a factory-installed subcloud failed.
