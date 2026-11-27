"""Keywords for the reloader application tarball in the platform helm directory."""

import re
from shlex import quote
from typing import List, Optional

from config.configuration_manager import ConfigurationManager
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.applications.reloader.object.reloader_static_overrides_output import ReloaderStaticOverridesOutput
from keywords.linux.ls.ls_keywords import LsKeywords

TARBALL_PREFIX = "reloader-"
TARBALL_SUFFIX = ".tgz"
STATIC_OVERRIDES_FILE_NAME = "reloader-static-overrides.yaml"


class ReloaderHelmPackageKeywords(BaseKeyword):
    """Find the reloader tarball in the helm directory and read what it declares."""

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    @staticmethod
    def get_version_from_path(tarball_path: str) -> str:
        """Return the part of the file name between ``reloader-`` and ``.tgz``.

        Args:
            tarball_path (str): the path or file name of the tarball.

        Returns:
            str: the version string as written in the file name.

        Raises:
            KeywordException: if the file name does not have the expected shape.
        """
        file_name = tarball_path.rsplit("/", 1)[-1]
        if not (file_name.startswith(TARBALL_PREFIX) and file_name.endswith(TARBALL_SUFFIX)):
            raise KeywordException(f"'{tarball_path}' is not named {TARBALL_PREFIX}<version>{TARBALL_SUFFIX}")
        return file_name[len(TARBALL_PREFIX) : -len(TARBALL_SUFFIX)]

    @staticmethod
    def select_highest_version(tarball_paths: List[str]) -> str:
        """Return the tarball with the highest version, comparing the digit runs of the version as numbers.

        Args:
            tarball_paths (List[str]): the candidate paths.

        Returns:
            str: the path whose version sorts highest.

        Raises:
            KeywordException: if the list is empty.
        """
        if not tarball_paths:
            raise KeywordException("No reloader tarball to choose from")
        return max(tarball_paths, key=lambda path: [int(number) for number in re.findall(r"\d+", ReloaderHelmPackageKeywords.get_version_from_path(path))])

    def get_tarball_paths(self) -> List[str]:
        """List the reloader tarballs in the application helm directory.

        Returns:
            List[str]: the matching paths, empty when there is none.
        """
        base_path = ConfigurationManager.get_app_config().get_base_application_path()
        return LsKeywords(self.ssh_connection).get_matching_files(f"{base_path}{TARBALL_PREFIX}*{TARBALL_SUFFIX}")

    def get_tarball_path(self, explicit_path: Optional[str] = None) -> str:
        """Return the tarball under test.

        An explicit path wins. Otherwise the only tarball is used, or the highest version when
        there are several; every candidate is logged.

        Args:
            explicit_path (Optional[str]): a path given by the caller, used as is when set.

        Returns:
            str: the path of the tarball under test.

        Raises:
            KeywordException: if no tarball exists.
        """
        if explicit_path:
            get_logger().log_info(f"Using the explicit tarball {explicit_path}")
            return explicit_path
        candidates = self.get_tarball_paths()
        get_logger().log_info(f"Reloader tarballs found: {candidates}")
        if not candidates:
            raise KeywordException("No reloader tarball was found in the application helm directory")
        return self.select_highest_version(candidates)

    def get_checksum_and_size(self, file_path: str) -> str:
        """Return a fingerprint of a file made of its sha256 checksum and its size.

        Args:
            file_path (str): the path on the controller.

        Returns:
            str: ``<sha256> <size in bytes>``.
        """
        output = self.ssh_connection.send(f"sha256sum {quote(file_path)} && stat -c %s {quote(file_path)}")
        self.validate_success_return_code(self.ssh_connection)
        return self.parse_checksum_and_size(output)

    @staticmethod
    def parse_checksum_and_size(output: List[str]) -> str:
        """Build the fingerprint from the output lines of ``sha256sum <file>`` followed by ``stat -c %s <file>``.

        Args:
            output (List[str]): the output lines, the checksum line first and the size line last.

        Returns:
            str: ``<sha256> <size in bytes>``.

        Raises:
            KeywordException: if the output is not exactly one checksum line and one numeric size line, so extra lines raise.
        """
        lines = [line.strip() for line in output if line.strip()]
        if len(lines) != 2 or not lines[1].isdigit():
            raise KeywordException(f"Cannot read a checksum line and a size line from: {lines}")
        return f"{lines[0].split()[0]} {lines[1]}"

    def get_static_overrides(self, tarball_path: str) -> ReloaderStaticOverridesOutput:
        """Read the static overrides out of the tarball without changing the system.

        Args:
            tarball_path (str): the tarball on the controller.

        Returns:
            ReloaderStaticOverridesOutput: the image repository and tag the tarball declares.

        Raises:
            KeywordException: if the tarball holds no static overrides file.
        """
        listing = self.ssh_connection.send(f"tar -tzf {quote(tarball_path)}")
        self.validate_success_return_code(self.ssh_connection)
        members = [line.strip() for line in listing if line.strip().endswith(STATIC_OVERRIDES_FILE_NAME)]
        if not members:
            raise KeywordException(f"{tarball_path} holds no {STATIC_OVERRIDES_FILE_NAME}")
        output = self.ssh_connection.send(f"tar -xzOf {quote(tarball_path)} {quote(members[0])}")
        self.validate_success_return_code(self.ssh_connection)
        return ReloaderStaticOverridesOutput("\n".join(output))
