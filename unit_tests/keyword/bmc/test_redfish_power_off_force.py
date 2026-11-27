"""Unit tests for RedFishChassisPowerKeywords.power_off_force."""

import unittest
from unittest.mock import MagicMock, patch

from keywords.bmc.redfish.chassis.power.redfish_chassis_power_keywords import RedFishChassisPowerKeywords

MODULE = "keywords.bmc.redfish.chassis.power.redfish_chassis_power_keywords"


class TestPowerOffForce(unittest.TestCase):
    """The forced power-off sends ForceOff only, once, and never falls back to another reset type."""

    def build(self, allowable_values: list, status: int = 204) -> RedFishChassisPowerKeywords:
        """Build the keywords on a mocked Redfish client.

        Args:
            allowable_values (list): the reset types the BMC allows.
            status (int): the HTTP status of the reset request.

        Returns:
            RedFishChassisPowerKeywords: the keywords.
        """
        with patch(f"{MODULE}.RedFishClient") as client, patch(f"{MODULE}.GetSystemInfo") as system_info:
            reset = system_info.return_value.get_system_info.return_value.get_computer_system_reset.return_value
            reset.get_reset_type_allowable_values.return_value = allowable_values
            reset.get_target.return_value = "/reset"
            client.return_value.post.return_value = MagicMock(status=status)
            keywords = RedFishChassisPowerKeywords("bmc.invalid", "user", "secret")
        self.client = keywords.redfish_client
        return keywords

    def test_sends_force_off_once_even_when_other_types_are_allowed(self):
        """ForceOff is the type sent, once, whatever else the BMC allows."""
        keywords = self.build(["GracefulShutdown", "ForceOff", "On"])
        keywords.power_off_force()
        self.client.post.assert_called_once_with("/reset", body={"ResetType": "ForceOff"})

    def test_not_allowed_sends_nothing(self):
        """A BMC without ForceOff raises before any request."""
        keywords = self.build(["GracefulShutdown", "On"])
        with self.assertRaises(ValueError):
            keywords.power_off_force()
        self.client.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
