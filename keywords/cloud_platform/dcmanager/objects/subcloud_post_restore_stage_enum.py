from enum import Enum


class SubcloudPostRestoreStageEnum(Enum):
    """Stages a subcloud moves through after a restore, in order.

    Used by the post-restore keyword to track and report each subcloud's progress.
    """

    REINSTALL_TRIGGERED = "reinstall-triggered"  # 'system host-reinstall' sent, host not yet offline.
    REINSTALLING = "reinstalling"  # Host went offline and is reinstalling.
    REINSTALLED = "reinstalled"  # Host came back online, still locked.
    UNLOCKING = "unlocking"  # 'system host-unlock' sent for the remaining locked hosts.
    WAITING_ALARMS = "waiting-alarms"  # All hosts unlocked/enabled/available; waiting for alarms to clear.
    RESTORE_COMPLETING = "restore-completing"  # 'system restore-complete' sent; waiting for the restore alarm to clear.
    COMPLETE = "complete"  # Restore alarm cleared.
    FAILED = "failed"  # A stage timed out or a command failed.
