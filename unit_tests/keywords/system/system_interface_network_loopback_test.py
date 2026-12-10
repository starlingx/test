"""Unit tests for the interface-network listing and the loopback check used before the SX to DX migration."""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.system.interface import system_interface_network_keywords as keywords_module
from keywords.cloud_platform.system.interface.objects.system_interface_network_output import SystemInterfaceNetworkOutput
from keywords.cloud_platform.system.interface.system_interface_network_keywords import SystemInterfaceNetworkKeywords

HEADER = [
    "+--------------+--------------------------------------+--------+--------------+\n",
    "| hostname     | uuid                                 | ifname | network_name |\n",
    "+--------------+--------------------------------------+--------+--------------+\n",
]
FOOTER = ["+--------------+--------------------------------------+--------+--------------+\n"]


def _row(ifname: str, network: str, uuid: str) -> str:
    """Build one table row of 'system interface-network-list'.

    Args:
        ifname (str): Interface name.
        network (str): Network name.
        uuid (str): UUID of the assignment.

    Returns:
        str: The table row.
    """
    return f"| controller-0 | {uuid} | {ifname:<6} | {network:<12} |\n"


UUID_1 = "0d8f4b0b-1111-4111-8111-000000000001"
UUID_2 = "0d8f4b0b-2222-4222-8222-000000000002"
UUID_3 = "0d8f4b0b-3333-4333-8333-000000000003"

GOOD_OUTPUT = HEADER + [_row("oam0", "oam", UUID_1), _row("mgmt0", "mgmt", UUID_2), _row("mgmt0", "cluster-host", UUID_3)] + FOOTER
LOOPBACK_OUTPUT = HEADER + [_row("oam0", "oam", UUID_1), _row("lo", "mgmt", UUID_2), _row("lo", "cluster-host", UUID_3)] + FOOTER


class SystemInterfaceNetworkOutputTest(unittest.TestCase):
    """Parsing of 'system interface-network-list'."""

    def test_rows_are_parsed(self) -> None:
        """Every row becomes an object with host, uuid, interface and network."""
        networks = SystemInterfaceNetworkOutput(GOOD_OUTPUT).get_interface_networks()
        self.assertEqual(len(networks), 3)
        self.assertEqual(networks[0].get_hostname(), "controller-0")
        self.assertEqual(networks[0].get_uuid(), UUID_1)
        self.assertEqual(networks[0].get_interface_name(), "oam0")
        self.assertEqual(networks[0].get_network_name(), "oam")

    def test_networks_on_interface(self) -> None:
        """Networks are returned per interface, in output order."""
        output = SystemInterfaceNetworkOutput(LOOPBACK_OUTPUT)
        self.assertEqual(output.get_network_names_on_interface("lo"), ["mgmt", "cluster-host"])
        self.assertEqual(output.get_network_names_on_interface("oam0"), ["oam"])
        self.assertEqual(output.get_network_names_on_interface("missing"), [])


class SystemInterfaceNetworkLoopbackCheckTest(unittest.TestCase):
    """Behaviour of validate_no_network_on_loopback."""

    def _run(self, table_output: list) -> tuple:
        """Run the check against mocks.

        Args:
            table_output (list): Lines returned by 'system interface-network-list'.

        Returns:
            tuple: The ssh mock, any raised exception (or None) and the errors logged.
        """
        ssh = NonCallableMagicMock()
        ssh.send.return_value = table_output
        ssh.get_return_code.return_value = 0
        error = None
        with patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger") as validation_logger, patch.object(keywords_module, "get_logger") as keyword_logger:
            try:
                SystemInterfaceNetworkKeywords(ssh).validate_no_network_on_loopback("controller-0")
            except Exception as exception:  # noqa: BLE001 - the test inspects the exception
                error = exception
        logged = " | ".join(str(call.args[0]) for call in keyword_logger.return_value.log_error.call_args_list + validation_logger.return_value.log_error.call_args_list)
        return ssh, error, logged

    def test_passes_when_nothing_is_on_loopback(self) -> None:
        """No network on 'lo' passes and the right command is run."""
        ssh, error, logged = self._run(GOOD_OUTPUT)
        self.assertIsNone(error)
        self.assertEqual(logged, "")
        self.assertIn("system interface-network-list controller-0", ssh.send.call_args.args[0])

    def test_fails_naming_the_networks_on_loopback(self) -> None:
        """Networks on 'lo' fail the check and the log names them."""
        _, error, logged = self._run(LOOPBACK_OUTPUT)
        self.assertIsNotNone(error)
        self.assertIn("mgmt, cluster-host", logged)
        self.assertIn("loopback", logged)


if __name__ == "__main__":
    unittest.main()
