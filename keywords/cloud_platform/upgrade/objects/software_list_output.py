"""Software List Output."""

import re
from typing import List

from framework.validation.validation import validate_equals_with_retry
from keywords.cloud_platform.system.system_table_parser import SystemTableParser
from keywords.cloud_platform.upgrade.objects.software_list_object import SoftwareListObject


class SoftwareListOutput:
    """
    Parses the output of the 'software list' command into structured objects.

    This class uses SystemTableParser to convert the raw CLI output of
    'software list' into a list of SoftwareListObject entries.
    """

    def __init__(self, software_list_output: str):
        """
        Initialize and parse the software list output.

        Args:
            software_list_output (str): Raw output from 'software list' command.
        """
        self.software_list: List[SoftwareListObject] = []
        system_table_parser = SystemTableParser(software_list_output)
        self.output_values = system_table_parser.get_output_values_list()

        for value in self.output_values:
            software_list_object = SoftwareListObject(
                value["Release"],
                value["RR"],
                value["State"],
            )
            self.software_list.append(software_list_object)

    def get_software_lists(self) -> List[SoftwareListObject]:
        """
        Get all software list objects.

        Returns:
            List[SoftwareListObject]: Parsed software entries.
        """
        return self.software_list

    def get_software_list_details(self) -> List[dict]:
        """
        Get software list details in a list of dictionaries.

        Returns:
            List[dict]: Parsed release table rows.
        """
        return self.output_values

    def get_release_name_by_state(self, state: str) -> List[str]:
        """
        Get names of all releases with a given state.

        Args:
            state (str): Desired software release state (e.g., "deployed").

        Returns:
            List[str]: Matching release names.
        """
        return [entry["Release"] for entry in self.output_values if entry["State"] == state]

    def get_product_version_by_state(self, state: str) -> List[str]:
        """
        Get software version of all releases with a given state.

        Args:
            state (str): Desired software release state (e.g., "deployed").

        Returns:
            List[str]: Matching release names.
        """
        product_version = []
        for entry in self.output_values:
            if entry["State"] == state:
                match = re.search(r"(\d+\.\d+)", entry["Release"])
                product_version.append(match.group(1) if match else "")
        return product_version

    def get_product_version_with_patch_by_state(self, state: str) -> List[str]:
        """
        Get software version of all releases with a given state.

        Args:
            state (str): Desired software release state (e.g., "deployed").

        Returns:
            List[str]: Matching release names.
        """
        product_version = []
        for entry in self.output_values:
            if entry["State"] == state:
                match = re.search(r"(\d+\.\d+\.\d+)", entry["Release"])
                product_version.append(match.group(1) if match else "")
        return product_version

    def get_deployed_release_names(self) -> List[str]:
        """
        Get names of all releases in a deployed or deployed-partial state.

        Returns:
            List[str]: Release names with state 'deployed' or 'deployed-partial'.
        """
        return [entry["Release"] for entry in self.output_values if entry["State"] in ("deployed", "deployed-partial")]

    def system_has_patch(self) -> str:
        """
        Verify if the system has a patch value differant from 0.

        Returns:
            str: Release value with patch. None if system has no patch.
        """
        deployed_versions = self.get_product_version_with_patch_by_state("deployed") + self.get_product_version_with_patch_by_state("deployed-partial")
        release = max(deployed_versions)
        patch = re.findall(r"(\.\d+)", release)[1]

        if not patch or patch == ".0":
            return None
        return release

    def get_release_state_by_release_name(self, release_name: str) -> str:
        """
        Get the state of a release by its name.

        Args:
            release_name (str): Software release name.

        Returns:
            str: State of the release (e.g., "available", "deployed"). Empty string if not found.
        """
        for entry in self.output_values:
            if entry["Release"] == release_name:
                return entry["State"]
        return ""

    def get_software_list_object_by_release_name(self, release_name: str) -> SoftwareListObject:
        """
        Get the software list entry of a release.

        Args:
            release_name (str): Software release name.

        Returns:
            SoftwareListObject: Entry of the release.

        Raises:
            ValueError: If the release is not in the list.
        """
        for software in self.software_list:
            if software.get_release() == release_name:
                return software
        raise ValueError(f"Release '{release_name}' is not in the software list.")

    def get_latest_deployed_release(self) -> str:
        """
        Get the deployed release with the highest version.

        Versions are compared as numbers, so '<prefix>-26.10.100' is higher than '<prefix>-26.10.99'.

        Returns:
            str: Name of the highest deployed release.

        Raises:
            ValueError: If no release is in the 'deployed' state.
        """
        deployed_releases = self.get_release_name_by_state("deployed")
        if not deployed_releases:
            raise ValueError("No release is in the 'deployed' state.")
        return max(deployed_releases, key=lambda name: [int(part) for part in re.findall(r"\d+", name.split("-", 1)[-1])])

    def has_release_for_patch_file(self, patch_file_path: str) -> bool:
        """
        Check whether a release matching a patch file is present in the list.

        The patch file name starts with the release version, for example
        '26.10.200-software-rr.patch' matches the release '<prefix>-26.10.200'.
        The match uses only the release version, so every patch file of the same version
        (for example '26.10.200-kernel-rr.patch' and '26.10.200-autoupdate-false-rr.patch')
        matches the same release. It cannot tell which of those files the release was uploaded from.

        Args:
            patch_file_path (str): Path to the .patch file.

        Returns:
            bool: True if a matching release is in the list, False otherwise.
        """
        return self._find_release_for_patch_file(patch_file_path) is not None

    def get_release_name_by_patch_file(self, patch_file_path: str) -> str:
        """
        Get the name of the release matching a patch file.

        The match uses only the release version, so every patch file of the same version
        (for example '26.10.200-kernel-rr.patch' and '26.10.200-autoupdate-false-rr.patch')
        matches the same release. It cannot tell which of those files the release was uploaded from.

        Args:
            patch_file_path (str): Path to the .patch file.

        Returns:
            str: Release name matching the patch file.

        Raises:
            ValueError: If no release matches the patch file.
        """
        release_name = self._find_release_for_patch_file(patch_file_path)
        if release_name is None:
            raise ValueError(f"No release in the software list matches patch file '{patch_file_path}'.")
        return release_name

    def _find_release_for_patch_file(self, patch_file_path: str) -> str | None:
        """
        Find the release whose version appears at the start of the patch file name.

        Args:
            patch_file_path (str): Path to the .patch file.

        Returns:
            str | None: Matching release name, or None if there is no match.
        """
        file_name = patch_file_path.rsplit("/", 1)[-1]
        for entry in self.output_values:
            release_name = entry["Release"]
            release_version = release_name.split("-", 1)[-1]
            if re.match(rf"{re.escape(release_version)}(?!\.?\d)", file_name):
                return release_name
        return None

    def wait_for_release_state(self, release_name: str, expected_state: str, timeout: int = 300) -> None:
        """
        Wait for software release to reach the desired state.

        Args:
            release_name (str): Software release name.
            expected_state (str): Desired release state to wait for.
            timeout (int): Timeout for waiting.
        """

        def check_state() -> bool:
            """
            Checks if the prestage has been completed.

            Returns:
                bool: If prestage status is correct.
            """
            release_state = self.get_release_state_by_release_name(release_name)
            if release_state == "unavailable":
                return "failed"
            return release_state == expected_state

        validate_equals_with_retry(function_to_execute=check_state, expected_value=True, validation_description=f"Waiting for release {release_name} to reach {expected_state}.", timeout=timeout, polling_sleep_time=10, failure_values=["failed"])

    def __str__(self) -> str:
        """
        Return a human-readable string representation of the software list.

        Returns:
            str: Formatted software entries as strings.
        """
        return "\n".join([str(entry) for entry in self.software_list])

    def __repr__(self) -> str:
        """
        Return the developer-facing representation of the object.

        Returns:
            str: Class name and row count.
        """
        return f"{self.__class__.__name__}(rows={len(self.software_list)})"
