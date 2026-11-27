"""Unit tests for the bounded hold on the unannotated control of the reload check.

The hold exists because a reloader that wrongly rolls the control does so after it rolled the probe,
so the snapshot that proved the probe is too early to prove the control. Each negative case changes
one field of the control only. The snapshots are fed in directly: nothing here needs a cluster.
"""

import unittest
from unittest.mock import patch

from keywords.cloud_platform.upgrade.objects.reloader_rollout_readout import ReloaderRolloutReadout
from keywords.cloud_platform.upgrade.objects.workload_snapshot import ENV_VALUE_UNREADABLE, UID_UNREADABLE, WorkloadSnapshot
from keywords.cloud_platform.upgrade.reloader_restart_keywords import ReloaderRestartKeywords


def readout(control: WorkloadSnapshot) -> ReloaderRolloutReadout:
    """Build a readout with a fixed probe and the given control.

    Args:
        control (WorkloadSnapshot): the control snapshot.

    Returns:
        ReloaderRolloutReadout: the paired snapshot.
    """
    return ReloaderRolloutReadout(WorkloadSnapshot("probe-uid", 3, 3, "1/1"), control, "value")


BASELINE_CONTROL = WorkloadSnapshot("control-uid", 1, 1, "1/1")


class TestControlHold(unittest.TestCase):
    """The control must stay unmoved and ready for the whole hold."""

    def setUp(self):
        """Silence the loggers, make the hold short and build a keyword without a connection."""
        self.patchers = [
            patch("keywords.base_keyword.get_logger"),
            patch("framework.validation.validation.get_logger"),
            patch("keywords.cloud_platform.upgrade.reloader_restart_keywords.get_logger"),
            patch.object(ReloaderRestartKeywords, "ROLLOUT_POLL_INTERVAL", 0),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.keywords = ReloaderRestartKeywords.__new__(ReloaderRestartKeywords)

    def hold_against(self, observed_control: WorkloadSnapshot) -> None:
        """Run a one-second hold that always reads the given control.

        Args:
            observed_control (WorkloadSnapshot): what every snapshot read reports for the control.
        """
        with patch.object(ReloaderRestartKeywords, "_read_snapshot", return_value=readout(observed_control)):
            self.keywords._hold_control_unmoved("ns", "core", readout(BASELINE_CONTROL), 1)

    def test_an_unmoved_ready_control_passes(self):
        """A control with the baseline identity and generation, still ready, passes."""
        self.hold_against(WorkloadSnapshot("control-uid", 1, 1, "1/1"))

    def test_a_rolled_dead_or_unread_control_fails(self):
        """A new pod uid, a higher generation, a pod that is not ready and a hold that read nothing each fail."""
        for observed in (WorkloadSnapshot("other-uid", 1, 1, "1/1"), WorkloadSnapshot("control-uid", 2, 2, "1/1"), WorkloadSnapshot("control-uid", 1, 1, "0/1"), WorkloadSnapshot(UID_UNREADABLE, 1, 1, "1/1")):
            with self.subTest(observed=observed), self.assertRaisesRegex(Exception, "Validation Failed"):
                self.hold_against(observed)

    def test_one_readable_read_among_failed_ones_is_enough(self):
        """A transient failure between readable reads is not a roll."""
        reads = [readout(WorkloadSnapshot(UID_UNREADABLE, 1, 1, "1/1")), readout(BASELINE_CONTROL)]
        with patch.object(ReloaderRestartKeywords, "_read_snapshot", side_effect=reads), patch("keywords.cloud_platform.upgrade.reloader_restart_keywords.time.time", side_effect=[0, 0, 5, 5]):
            self.keywords._hold_control_unmoved("ns", "core", readout(BASELINE_CONTROL), 1)

    def hold_with_control_value(self, observed_value: str) -> None:
        """Run a hold that ends by reading the control environment.

        Args:
            observed_value (str): the environment value the control pod reports.
        """
        with patch.object(ReloaderRestartKeywords, "_read_snapshot", return_value=readout(BASELINE_CONTROL)), patch.object(ReloaderRestartKeywords, "_read_pod_name", return_value="control-pod"), patch.object(ReloaderRestartKeywords, "_read_env_value", return_value=observed_value):
            self.keywords._hold_control_unmoved("ns", "core", readout(BASELINE_CONTROL), 1, "control-core-configmap-initial")

    def test_the_control_environment_is_checked_at_the_end(self):
        """The starting value and an unreadable environment pass; a changed value means the control restarted."""
        self.hold_with_control_value("control-core-configmap-initial")
        self.hold_with_control_value(ENV_VALUE_UNREADABLE)
        with self.assertRaisesRegex(Exception, "Validation Failed"):
            self.hold_with_control_value("control-core-configmap-changed")


if __name__ == "__main__":
    unittest.main()
