from typing import List, NamedTuple, Optional

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.dcmanager.objects.sx_to_dx_migration_file_generator import SxToDxMigrationFileGenerator
from keywords.files.file_keywords import FileKeywords


class SimplexDeploymentFiles(NamedTuple):
    """Paths, on the system controller, of the generated files used to deploy a subcloud as AIO-SX."""

    bootstrap_file: str
    deployment_config_file: str
    install_file: str

    def get_paths(self) -> List[str]:
        """Get the paths of all the generated files.

        Returns:
            List[str]: The bootstrap values, deployment config and install values paths.
        """
        return [self.bootstrap_file, self.deployment_config_file, self.install_file]


class SubcloudSxToDxMigrationFilesKeywords(BaseKeyword):
    """Keywords that generate, during the test, the files of the AIO-SX to AIO-DX migration.

    A lab that can run the migration test describes its subcloud as AIO-DX, because the subcloud has two servers. The
    files of the AIO-SX deployment, and the deployment config that only adds controller-1, are derived from the standard
    AIO-DX files of the subcloud (bootstrap values, install values and deployment config). They are written to owner-only
    files on the system controller, and the caller removes them after use. The standard files are never changed.

    The content of the files is read and written over SFTP and handled by SxToDxMigrationFileGenerator, so it is never
    part of a command line or of a keyword argument, which are logged.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller of the system controller.
        """
        self.ssh_connection = ssh_connection

    def create_simplex_deployment_files(self, subcloud_name: str) -> SimplexDeploymentFiles:
        """Generate the files used to deploy a subcloud as AIO-SX from its standard AIO-DX files.

        Everything is derived before the first file is written, so a standard file that cannot be used stops the run
        with nothing left behind. If a write fails, the files already written are removed.

        Args:
            subcloud_name (str): Name of the subcloud.

        Returns:
            SimplexDeploymentFiles: Paths of the generated AIO-SX bootstrap values, deployment config and install values.

        Raises:
            KeywordException: If a standard file cannot be read or does not describe an AIO-DX subcloud.
        """
        subcloud_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
        bootstrap_values = self._read_standard_file(subcloud_assets.get_bootstrap_file())
        deployment_config = self._read_standard_file(subcloud_assets.get_deployment_config_file())
        install_values = self._read_standard_file(subcloud_assets.get_install_file())

        generator = SxToDxMigrationFileGenerator
        floating_address = generator.get_floating_oam_address(bootstrap_values)
        simplex_texts = {
            "bootstrap_file": generator.make_simplex_bootstrap_values(bootstrap_values),
            "deployment_config_file": generator.make_simplex_deployment_config(deployment_config),
            "install_file": generator.make_simplex_install_values(install_values, floating_address),
        }

        get_logger().log_info(f"Generating the AIO-SX files of subcloud '{subcloud_name}' from its AIO-DX files")
        file_keywords = FileKeywords(self.ssh_connection)
        written = {}
        try:
            for name, text in simplex_texts.items():
                written[name] = file_keywords.write_secret_file(secret=text)
        except BaseException:
            self.remove_files(list(written.values()))
            raise
        return SimplexDeploymentFiles(**written)

    def create_controller_1_deployment_config(self, subcloud_name: str) -> str:
        """Generate the deployment config that only adds controller-1 from the standard AIO-DX deployment config.

        Args:
            subcloud_name (str): Name of the subcloud.

        Returns:
            str: Path of the generated file on the system controller.

        Raises:
            KeywordException: If the standard deployment config cannot be read or does not describe controller-1.
        """
        subcloud_assets = ConfigurationManager.get_deployment_assets_config().get_subcloud_deployment_assets(subcloud_name)
        deployment_config = self._read_standard_file(subcloud_assets.get_deployment_config_file())
        text = SxToDxMigrationFileGenerator.make_controller_1_deployment_config(deployment_config)
        get_logger().log_info(f"Generating the controller-1 deployment config of subcloud '{subcloud_name}' from its AIO-DX deployment config")
        return FileKeywords(self.ssh_connection).write_secret_file(secret=text)

    def remove_files(self, paths: List[Optional[str]]) -> None:
        """Remove generated files from the system controller. A failure is logged and not raised.

        Args:
            paths (List[Optional[str]]): Paths of the generated files. Empty entries are ignored.
        """
        file_keywords = FileKeywords(self.ssh_connection)
        for path in paths:
            if path:
                file_keywords.remove_secret_file(path)

    def _read_standard_file(self, path: str) -> str:
        """Read a standard file of a subcloud from the system controller over SFTP, so its content is not written to the SSH log.

        Args:
            path (str): Path of the file on the system controller.

        Returns:
            str: The file content.

        Raises:
            KeywordException: If the file cannot be read.
        """
        try:
            lines = FileKeywords(self.ssh_connection).read_secret_file(path)
        except Exception as error:  # noqa: BLE001 - reported with the path
            raise KeywordException(f"Could not read '{path}' on the system controller: {error}")
        return "\n".join(lines) + "\n"
