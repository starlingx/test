import re

from framework.exceptions.keyword_exception import KeywordException


class ContainerdConfigOutput:
    """
    Class to parse the containerd configuration file, /etc/containerd/config.toml
    """

    # A 'sandbox_image = "<image>"' setting, as written in the CRI plugin section of the configuration.
    _SANDBOX_IMAGE_PATTERN = re.compile(r'^\s*sandbox_image\s*=\s*"(?P<image>[^"]+)"\s*$')

    def __init__(self, config_lines: str | list[str]):
        """
        Constructor

        Args:
            config_lines (str | list[str]): the content of the configuration file, as text or as a list of lines
        """
        lines = config_lines.splitlines() if isinstance(config_lines, str) else [line for chunk in config_lines for line in chunk.splitlines()]
        self.sandbox_images = [match.group("image") for match in map(self._SANDBOX_IMAGE_PATTERN.match, lines) if match]

    def get_sandbox_image(self) -> str:
        """
        Getter for the sandbox image, the image of the container that holds the network namespace of every pod

        Returns:
            str: the sandbox image reference

        Raises:
            KeywordException: if the configuration does not set exactly one sandbox image
        """
        if len(self.sandbox_images) != 1:
            raise KeywordException(f"Expected exactly one sandbox_image setting in the containerd configuration, found {self.sandbox_images}")
        return self.sandbox_images[0]
