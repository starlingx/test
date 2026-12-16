"""Unit tests for the bootstrap address used by 'dcmanager subcloud add'."""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from config.lab.objects.lab_type_enum import LabTypeEnum
from keywords.cloud_platform.dcmanager import dcmanager_subcloud_add_keywords as keywords_module
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords


class DcManagerSubcloudAddBootstrapAddressTest(unittest.TestCase):
    """A simplex subcloud bootstraps on its floating IP, a duplex subcloud on its controller-0 IP."""

    def _bootstrap_address(self, lab_type: str, controller_0: object) -> str:
        """Get the bootstrap address chosen for a subcloud of the given type.

        Args:
            lab_type (str): Lab type reported by the subcloud lab config.
            controller_0 (object): Node returned for 'controller-0', or None when the node is missing.

        Returns:
            str: The bootstrap address.
        """
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "ConfigurationManager") as configuration_manager:
            subcloud_config = configuration_manager.get_lab_config.return_value.get_subcloud.return_value
            subcloud_config.get_lab_type.return_value = lab_type
            subcloud_config.get_floating_ip.return_value = "2620::208"
            subcloud_config.get_node.return_value = controller_0
            return DcManagerSubcloudAddKeywords(NonCallableMagicMock())._get_bootstrap_address("subcloud1")

    def test_simplex_uses_floating_ip(self) -> None:
        """A simplex subcloud is bootstrapped on its floating IP."""
        self.assertEqual(self._bootstrap_address(LabTypeEnum.SIMPLEX.value, None), "2620::208")

    def test_duplex_uses_controller_0_ip(self) -> None:
        """A duplex subcloud has no floating address yet, so controller-0 is used."""
        controller_0 = NonCallableMagicMock()
        controller_0.get_ip.return_value = "2620::209"
        self.assertEqual(self._bootstrap_address(LabTypeEnum.DUPLEX.value, controller_0), "2620::209")

    def test_duplex_without_controller_0_fails(self) -> None:
        """A duplex subcloud without a controller-0 node cannot be bootstrapped."""
        with self.assertRaises(ValueError):
            self._bootstrap_address(LabTypeEnum.DUPLEX.value, None)
