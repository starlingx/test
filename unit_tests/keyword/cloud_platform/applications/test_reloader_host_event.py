"""Unit tests for the reloader host-event keywords: grants, the recovery order and boot counting."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.reloader.object.reloader_run_state import ReloaderRunState
from keywords.cloud_platform.applications.reloader.reloader_host_event_keywords import ReloaderHostEventKeywords
from keywords.cloud_platform.applications.reloader.reloader_host_safety_keywords import CLASS_LOCK, CLASS_REBOOT, ReloaderHostSafetyKeywords

SAFETY_MODULE = "keywords.cloud_platform.applications.reloader.reloader_host_safety_keywords"


class TestReloaderHostEventPureLogic(unittest.TestCase):
    """A grant is given only by the value 1, the recovery runs in order, and a boot count must be readable."""

    def test_only_the_value_one_grants_a_class(self):
        """Unset, empty and other values leave the class missing, and the missing variables are named."""
        environment = {"RELOADER_ALLOW_LOCK": "1", "RELOADER_ALLOW_REBOOT": "true"}
        self.assertEqual(ReloaderHostSafetyKeywords.find_missing_grants([CLASS_LOCK, CLASS_REBOOT], environment), ["RELOADER_ALLOW_REBOOT"])
        self.assertEqual(ReloaderHostSafetyKeywords.find_missing_grants([CLASS_LOCK], environment), [])

    def test_recover_puts_the_lab_back_in_order(self):
        """Chassis on, then platform wait, unlock, controllers wait, swact; a failed step marks the run not recovered."""
        calls = MagicMock()
        power = calls.power
        power.get_power_state.return_value = "Off"
        run = ReloaderRunState(False)
        with patch.dict(os.environ, {"RELOADER_ALLOW_SWACT": "1"}), patch(f"{SAFETY_MODULE}.get_logger"), patch(f"{SAFETY_MODULE}.ReloaderHostEventKeywords", calls.events), patch(f"{SAFETY_MODULE}.SystemHostLockKeywords", calls.lock), patch(f"{SAFETY_MODULE}.SystemHostSwactKeywords", calls.swact), patch(f"{SAFETY_MODULE}.SystemHostListKeywords") as hosts:
            hosts.return_value.get_active_controller.return_value.get_host_name.return_value = "controller-1"
            safety = ReloaderHostSafetyKeywords(run, lambda: power)
            safety.begin_case("controller-0", ["250.001"])
            safety.track_lock("controller-1", True)
            safety.track_power("controller-1")
            safety.send_once("bmc-force-off:controller-1")
            safety.recover()
            self.assertTrue(run.is_recovered())
            self.assertEqual([call[0] for call in calls.mock_calls if call[0] in ("power.power_on", "events.wait_for_active_ssh", "lock().ensure_host_unlocked", "events().wait_for_controllers_available", "swact().ensure_controller_is_active")], ["power.power_on", "events.wait_for_active_ssh", "lock().ensure_host_unlocked", "events().wait_for_controllers_available", "swact().ensure_controller_is_active"])
            calls.events.wait_for_active_ssh.side_effect = TimeoutError("down")
            with self.assertRaises(TimeoutError):
                safety.recover()
        self.assertFalse(run.is_recovered())

    def test_boot_lines_are_counted_and_an_empty_read_is_not_readable(self):
        """One count per banner line over all the files, and zero lines raises instead of reading as zero boots."""
        lines = ["2024-01-01 kernel: Linux version 5.10 (build)", "unrelated line", "2024-02-01 kernel: Linux version 5.10 (build)"]
        self.assertEqual(ReloaderHostEventKeywords.count_boot_lines(lines), 2)
        with self.assertRaises(KeywordException):
            ReloaderHostEventKeywords.count_boot_lines(["unrelated line"])

    def test_controllers_are_available_only_when_every_one_is_unlocked_enabled_available(self):
        """One degraded controller, no controller and an unreadable host list are not available."""
        keywords = ReloaderHostEventKeywords.__new__(ReloaderHostEventKeywords)
        keywords.hosts = SimpleNamespace(get_controllers=MagicMock())

        def controller(availability: str) -> MagicMock:
            return MagicMock(**{"get_administrative.return_value": "unlocked", "get_operational.return_value": "enabled", "get_availability.return_value": availability})

        with patch("keywords.cloud_platform.applications.reloader.reloader_host_event_keywords.get_logger"), patch("keywords.base_keyword.get_logger"):
            for controllers, expected in (([controller("available")], True), ([controller("available"), controller("degraded")], False), ([], False)):
                keywords.hosts.get_controllers.return_value = controllers
                self.assertEqual(keywords.are_controllers_available(), expected)
            keywords.hosts.get_controllers.side_effect = RuntimeError("down")
            self.assertFalse(keywords.are_controllers_available())


if __name__ == "__main__":
    unittest.main()
