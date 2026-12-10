"""Unit tests for the keywords that write the generated AIO-SX to AIO-DX migration files to the system controller."""

import unittest
from unittest.mock import MagicMock, NonCallableMagicMock, patch

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.dcmanager import subcloud_sx_to_dx_migration_files_keywords as module
from keywords.cloud_platform.dcmanager.subcloud_sx_to_dx_migration_files_keywords import SimplexDeploymentFiles, SubcloudSxToDxMigrationFilesKeywords
from unit_tests.keywords.dcmanager.sx_to_dx_migration_file_generator_test import BOOTSTRAP_VALUES, DEPLOYMENT_CONFIG, INSTALL_VALUES

STANDARD_FILES = {"/sc/b.yaml": BOOTSTRAP_VALUES, "/sc/d.yaml": DEPLOYMENT_CONFIG, "/sc/i.yaml": INSTALL_VALUES}


def _run(action: str, files: dict = None, write_fails_at: int = None) -> tuple:
    """Run one keyword against a fake system controller.

    Args:
        action (str): "simplex" or "controller_1".
        files (dict): Standard files of the system controller, by path. Defaults to the AIO-DX test files.
        write_fails_at (int): Number of the write (starting at 1) that raises, or None.

    Returns:
        tuple: The result (or None), the raised exception (or None), the written files by path and the removed paths.
    """
    files = STANDARD_FILES if files is None else files
    written = {}
    removed = []

    def read_secret_file(path: str) -> list:
        """Read a file of the fake system controller.

        Args:
            path (str): Path of the file.

        Returns:
            list: The file lines.
        """
        if path not in files:
            raise FileNotFoundError(path)
        return files[path].splitlines()

    def write_secret_file(secret: str) -> str:
        """Write a file on the fake system controller.

        Args:
            secret (str): The content.

        Returns:
            str: The path of the file.
        """
        if write_fails_at == len(written) + 1:
            raise OSError("disk full")
        path = f"/tmp/.secret_{len(written) + 1}"
        written[path] = secret
        return path

    with patch("keywords.base_keyword.get_logger"), patch.object(module, "get_logger"), patch.object(module, "ConfigurationManager") as configuration_manager, patch.object(module, "FileKeywords") as file_class:
        assets = configuration_manager.get_deployment_assets_config.return_value.get_subcloud_deployment_assets.return_value
        assets.get_bootstrap_file.return_value = "/sc/b.yaml"
        assets.get_deployment_config_file.return_value = "/sc/d.yaml"
        assets.get_install_file.return_value = "/sc/i.yaml"
        file_class.return_value.read_secret_file.side_effect = read_secret_file
        file_class.return_value.write_secret_file.side_effect = lambda secret: write_secret_file(secret)
        file_class.return_value.remove_secret_file.side_effect = removed.append
        keywords = SubcloudSxToDxMigrationFilesKeywords(NonCallableMagicMock())
        result = error = None
        try:
            result = keywords.create_simplex_deployment_files("subcloud1") if action == "simplex" else keywords.create_controller_1_deployment_config("subcloud1")
        except Exception as exception:  # noqa: BLE001 - the test inspects the exception
            error = exception
    return result, error, written, removed


class CreateSimplexDeploymentFilesTest(unittest.TestCase):
    """Generating and writing the AIO-SX files."""

    def test_three_files_are_written_and_returned(self) -> None:
        """The bootstrap values, deployment config and install values are written in that order."""
        result, error, written, _ = _run("simplex")
        self.assertIsNone(error)
        self.assertEqual(result, SimplexDeploymentFiles("/tmp/.secret_1", "/tmp/.secret_2", "/tmp/.secret_3"))
        self.assertIn("system_mode: simplex", written["/tmp/.secret_1"])
        self.assertNotIn("controller-1", written["/tmp/.secret_2"])
        self.assertIn("bootstrap_address: fd01:6::2", written["/tmp/.secret_3"])

    def test_paths_lists_all_the_files(self) -> None:
        """get_paths gives every path, so the caller can remove them."""
        self.assertEqual(SimplexDeploymentFiles("a", "b", "c").get_paths(), ["a", "b", "c"])

    def test_a_missing_standard_file_is_reported_with_its_path_and_nothing_is_written(self) -> None:
        """An unreadable standard file stops the run before any file is written."""
        files = {key: value for key, value in STANDARD_FILES.items() if key != "/sc/i.yaml"}
        _, error, written, _ = _run("simplex", files)
        self.assertIsInstance(error, KeywordException)
        self.assertIn("/sc/i.yaml", str(error))
        self.assertEqual(written, {})

    def test_a_standard_file_that_is_not_aio_dx_writes_nothing(self) -> None:
        """A bootstrap file that cannot be converted stops the run before any file is written."""
        files = dict(STANDARD_FILES, **{"/sc/b.yaml": BOOTSTRAP_VALUES.replace("system_mode: duplex", "system_mode: simplex")})
        _, error, written, _ = _run("simplex", files)
        self.assertIsInstance(error, KeywordException)
        self.assertEqual(written, {})

    def test_files_already_written_are_removed_when_a_write_fails(self) -> None:
        """No secret file is left on the system controller after a failed write."""
        _, error, written, removed = _run("simplex", write_fails_at=3)
        self.assertIsInstance(error, OSError)
        self.assertEqual(sorted(removed), sorted(written))
        self.assertEqual(len(removed), 2)

    def test_the_standard_files_are_not_written(self) -> None:
        """Only generated files are written: the standard paths are never targets."""
        _, _, written, _ = _run("simplex")
        self.assertFalse(set(written) & set(STANDARD_FILES))


class CreateController1DeploymentConfigTest(unittest.TestCase):
    """Generating and writing the deployment config that only adds controller-1."""

    def test_the_file_is_written_and_its_path_returned(self) -> None:
        """The generated config holds the controller-1 host and not the system."""
        result, error, written, _ = _run("controller_1")
        self.assertIsNone(error)
        self.assertEqual(result, "/tmp/.secret_1")
        self.assertIn("name: controller-1", written["/tmp/.secret_1"])
        self.assertNotIn("kind: System", written["/tmp/.secret_1"])

    def test_a_missing_deployment_config_is_reported(self) -> None:
        """An unreadable standard file is reported with its path."""
        _, error, written, _ = _run("controller_1", {})
        self.assertIsInstance(error, KeywordException)
        self.assertIn("/sc/d.yaml", str(error))
        self.assertEqual(written, {})


class RemoveFilesTest(unittest.TestCase):
    """Removing generated files."""

    def test_every_path_is_removed_and_empty_entries_are_skipped(self) -> None:
        """Each given path is removed, and None or empty entries are ignored."""
        with patch("keywords.base_keyword.get_logger"), patch.object(module, "FileKeywords") as file_class:
            SubcloudSxToDxMigrationFilesKeywords(MagicMock()).remove_files(["/tmp/.secret_a", None, "", "/tmp/.secret_b"])
        self.assertEqual([call.args[0] for call in file_class.return_value.remove_secret_file.call_args_list], ["/tmp/.secret_a", "/tmp/.secret_b"])
