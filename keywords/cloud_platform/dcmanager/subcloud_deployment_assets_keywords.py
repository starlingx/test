from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.files.file_keywords import FileKeywords


class SubcloudDeploymentAssetsKeywords(BaseKeyword):
    """Keywords to check the subcloud deployment assets before a deploy."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the system controller that runs the deploy.
        """
        self.ssh_connection = ssh_connection

    def validate_subcloud_deployment_assets(self, subcloud_name: str) -> None:
        """Validate that the deployment asset files of a subcloud exist on the system controller.

        Args:
            subcloud_name (str): Name of the subcloud to be deployed.

        Raises:
            KeywordException: If a bootstrap, deploy config or install values file is missing.
        """
        sc_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
        file_keywords = FileKeywords(self.ssh_connection)
        missing = [path for path in (sc_assets.get_bootstrap_file(), sc_assets.get_deployment_config_file(), sc_assets.get_install_file()) if not path or not file_keywords.file_exists(path)]
        if missing:
            raise KeywordException(f"Deployment assets for subcloud '{subcloud_name}' not found on the system controller: {missing}")
