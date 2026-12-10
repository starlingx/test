"""Unit tests for 'dcmanager subcloud deploy config' with an explicit deployment config file."""

import unittest
from unittest.mock import NonCallableMagicMock, patch

from keywords.cloud_platform.dcmanager import dcmanager_subcloud_deploy_keywords as keywords_module
from keywords.cloud_platform.dcmanager.dcmanager_subcloud_deploy_keywords import DCManagerSubcloudDeployKeywords

DEFAULT_CONFIG_FILE = "/home/sysadmin/deployment-config-subcloud1.yaml"
DUPLEX_CONFIG_FILE = "/home/sysadmin/deployment-config-subcloud1-duplex.yaml"


class DcManagerSubcloudDeployConfigTest(unittest.TestCase):
    """Command building and status wait of dcmanager_subcloud_deploy_config."""

    def _run(self, **kwargs: str) -> tuple:
        """Run the keyword against mocks.

        Args:
            **kwargs (str): Extra arguments for dcmanager_subcloud_deploy_config.

        Returns:
            tuple: The ssh mock and the DcManagerSubcloudListKeywords class mock.
        """
        ssh = NonCallableMagicMock()
        ssh.get_return_code.return_value = 0
        with patch("keywords.base_keyword.get_logger"), patch.object(keywords_module, "ConfigurationManager") as configuration_manager, patch.object(keywords_module, "DcManagerSubcloudListKeywords") as list_keywords_class:
            lab_config = configuration_manager.get_lab_config.return_value
            lab_config.get_subcloud.return_value.get_admin_credentials.return_value.get_password.return_value = "sc-pw"
            assets = configuration_manager.get_deployment_assets_config.return_value.get_subcloud_deployment_assets.return_value
            assets.get_deployment_config_file.return_value = DEFAULT_CONFIG_FILE
            DCManagerSubcloudDeployKeywords(ssh).dcmanager_subcloud_deploy_config("subcloud1", **kwargs)
        return ssh, list_keywords_class

    def _sent_command(self, ssh: NonCallableMagicMock) -> str:
        """Get the command sent to the controller, with the openrc wrapper kept.

        Args:
            ssh (NonCallableMagicMock): The ssh mock.

        Returns:
            str: The command text.
        """
        return ssh.send.call_args.args[0]

    def test_default_uses_the_deployment_assets_config_file(self) -> None:
        """Without an explicit file the subcloud's regular deployment config is applied, as before."""
        ssh, list_keywords_class = self._run()
        command = self._sent_command(ssh)
        self.assertIn("dcmanager subcloud deploy config subcloud1 --sysadmin-password sc-pw", command)
        self.assertIn(f"--deploy-config {DEFAULT_CONFIG_FILE}", command)
        list_keywords_class.return_value.validate_subcloud_status.assert_called_once_with("subcloud1", "complete")

    def test_explicit_file_overrides_the_deployment_assets_config_file(self) -> None:
        """The AIO-DX file is applied instead of the default one."""
        ssh, list_keywords_class = self._run(deploy_config_file=DUPLEX_CONFIG_FILE)
        command = self._sent_command(ssh)
        self.assertIn(f"--deploy-config {DUPLEX_CONFIG_FILE}", command)
        self.assertNotIn(DEFAULT_CONFIG_FILE, command)
        list_keywords_class.return_value.validate_subcloud_status.assert_called_once_with("subcloud1", "complete")

    def test_no_wait_skips_the_status_check(self) -> None:
        """wait_for_status=False returns without polling the deploy status."""
        ssh, list_keywords_class = self._run(wait_for_status=False, deploy_config_file=DUPLEX_CONFIG_FILE)
        list_keywords_class.return_value.validate_subcloud_status.assert_not_called()


if __name__ == "__main__":
    unittest.main()
