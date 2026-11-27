"""Parsed static overrides of the reloader application package."""

from typing import Any, Optional

import yaml

from framework.exceptions.keyword_exception import KeywordException


class ReloaderStaticOverridesOutput:
    """The image coordinates read from the static overrides file inside the application tarball."""

    def __init__(self, overrides_text: str):
        """Parse the static overrides.

        The image block is searched for rather than read from a fixed path, so a change of nesting
        between application builds does not break the read. The first mapping named ``image`` that
        carries both a ``repository`` and a ``tag`` is used.

        Args:
            overrides_text (str): the YAML text of the static overrides file.

        Raises:
            KeywordException: if the text is not YAML or holds no image repository and tag.
        """
        try:
            document = yaml.safe_load(overrides_text)
        except yaml.YAMLError as error:
            raise KeywordException(f"The static overrides are not valid YAML: {error}") from error

        image_block = self._find_image_block(document)
        if image_block is None:
            raise KeywordException("The static overrides hold no 'image' block with a repository and a tag")
        self.image_repository = str(image_block["repository"])
        self.image_tag = str(image_block["tag"])

    @staticmethod
    def _find_image_block(node: Any) -> Optional[dict]:
        """Find the first mapping named image that has both a repository and a tag.

        Args:
            node (Any): a node of the parsed document.

        Returns:
            Optional[dict]: the image mapping, or None when there is none.
        """
        if isinstance(node, dict):
            candidate = node.get("image")
            if isinstance(candidate, dict) and "repository" in candidate and "tag" in candidate:
                return candidate
            for child in node.values():
                found = ReloaderStaticOverridesOutput._find_image_block(child)
                if found is not None:
                    return found
        return None

    def get_image_repository(self) -> str:
        """Return the image repository.

        Returns:
            str: the repository, for example the path without the tag.
        """
        return self.image_repository

    def get_image_tag(self) -> str:
        """Return the image tag.

        Returns:
            str: the tag.
        """
        return self.image_tag

    def __str__(self) -> str:
        """Return the image coordinates for logging.

        Returns:
            str: repository and tag.
        """
        return f"{self.image_repository}:{self.image_tag}"
