"""Unit tests for the optional file overrides of 'dcmanager subcloud add'."""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.dcmanager import dcmanager_subcloud_add_keywords as keywords_module
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_add_keywords import DcManagerSubcloudAddKeywords


class DcManagerSubcloudAddFilesTest(unittest.TestCase):
    """The bootstrap, deployment config and install files come from the assets unless overridden."""

    def _add(self, **overrides: str) -> str:
        """Run dcmanager_subcloud_add against mocks and return the command sent to the system controller.

        Args:
            **overrides (str): Optional bootstrap_file, deploy_config_file and install_file arguments.

        Returns:
            str: The command text sent over ssh.
        """
        ssh = NonCallableMagicMock()
        ssh.get_return_code.return_value = 0
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "ConfigurationManager") as configuration_manager, patch.object(keywords_module, "PowerKeywords"), patch.object(keywords_module, "DcManagerSubcloudListKeywords"), patch.object(keywords_module, "SubcloudDeploymentAssetsKeywords"):
            subcloud_config = configuration_manager.get_lab_config.return_value.get_subcloud.return_value
            subcloud_config.get_floating_ip.return_value = "2620::208"
            subcloud_config.get_admin_credentials.return_value.get_password.return_value = "sc-pw"
            subcloud_config.get_bm_password.return_value = "bmc-pw"
            assets = configuration_manager.get_deployment_assets_config.return_value.get_subcloud_deployment_assets.return_value
            assets.get_bootstrap_file.return_value = "/std/bootstrap.yaml"
            assets.get_deployment_config_file.return_value = "/std/deploy.yaml"
            assets.get_install_file.return_value = "/std/install.yaml"
            DcManagerSubcloudAddKeywords(ssh).dcmanager_subcloud_add("subcloud1", wait_for_status=False, **overrides)
        return ssh.send.call_args.args[0]

    def test_standard_files_are_used_by_default(self) -> None:
        """Existing callers keep using the files of the deployment assets."""
        command = self._add()
        self.assertIn("--bootstrap-values /std/bootstrap.yaml", command)
        self.assertIn("--deploy-config /std/deploy.yaml", command)
        self.assertIn("--install-values /std/install.yaml", command)
        self.assertIn("--bootstrap-address 2620::208", command)

    def test_overrides_replace_only_the_given_files(self) -> None:
        """An override replaces its own file and leaves the others from the deployment assets."""
        command = self._add(bootstrap_file="/sx/bootstrap.yaml", install_file="/sx/install.yaml")
        self.assertIn("--bootstrap-values /sx/bootstrap.yaml", command)
        self.assertIn("--install-values /sx/install.yaml", command)
        self.assertIn("--deploy-config /std/deploy.yaml", command)
        self.assertNotIn("/std/bootstrap.yaml", command)
        self.assertNotIn("/std/install.yaml", command)

    def test_all_three_overrides(self) -> None:
        """All three files can be overridden together, as the AIO-SX deployment does."""
        command = self._add(bootstrap_file="/sx/bootstrap.yaml", deploy_config_file="/sx/deploy.yaml", install_file="/sx/install.yaml")
        for expected in ("--bootstrap-values /sx/bootstrap.yaml", "--deploy-config /sx/deploy.yaml", "--install-values /sx/install.yaml"):
            self.assertIn(expected, command)
        self.assertNotIn("/std/", command)


if __name__ == "__main__":
    unittest.main()
