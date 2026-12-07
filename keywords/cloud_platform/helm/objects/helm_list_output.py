import json

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.helm.objects.helm_release_object import HelmReleaseObject


class HelmListOutput:
    """Parsed output of 'helm ls -o json'."""

    def __init__(self, helm_list_output: str | list[str]):
        """Constructor.

        'helm ls -o json' prints the releases as a JSON list on one line. Other lines, such as
        warnings mixed in from stderr, are skipped.

        Args:
            helm_list_output (str | list[str]): Raw output of 'helm ls -o json'.

        Raises:
            KeywordException: If no line holds a JSON list.
        """
        text = "".join(helm_list_output) if isinstance(helm_list_output, list) else helm_list_output
        self._releases: list[HelmReleaseObject] = []
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("["):
                continue
            try:
                items = json.loads(line)
            except ValueError:
                continue
            if isinstance(items, list):
                self._releases = [HelmReleaseObject(item.get("name"), item.get("namespace"), item.get("chart"), item.get("app_version"), item.get("revision"), item.get("status")) for item in items]
                return
        raise KeywordException(f"Could not find the JSON release list in helm ls output: {text}")

    def get_releases(self) -> list[HelmReleaseObject]:
        """Get all releases in the output.

        Returns:
            list[HelmReleaseObject]: The releases.
        """
        return list(self._releases)

    def get_release(self, release_name: str) -> HelmReleaseObject | None:
        """Get one release by name.

        Args:
            release_name (str): Release name.

        Returns:
            HelmReleaseObject | None: The release, or None if it is not in the output.
        """
        return next((release for release in self._releases if release.get_name() == release_name), None)

    def is_release_present(self, release_name: str) -> bool:
        """Check whether a release is in the output.

        Args:
            release_name (str): Release name.

        Returns:
            bool: True if the release is present.
        """
        return self.get_release(release_name) is not None
