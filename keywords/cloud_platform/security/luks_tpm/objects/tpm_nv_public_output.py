"""Output parser for tpm2_nvreadpublic."""

import re
from typing import Optional, Union

from keywords.cloud_platform.security.luks_tpm.objects.tpm_nv_index_info import TpmNvIndexInfo


class TpmNvPublicOutput:
    """Parser for tpm2_nvreadpublic output into TpmNvIndexInfo objects.

    Example output (the handle is printed without leading zeros):
        0x1800001:
          name: 000b...
          hash algorithm:
            friendly: sha256
            value: 0xB
          attributes:
            friendly: ownerwrite|ownerread|written
            value: 0x2000220
          size: 32
    """

    INDEX_PATTERN = re.compile(r"^\s*(0x[0-9a-fA-F]+):\s*$")
    SIZE_PATTERN = re.compile(r"^\s*size:\s*(\d+)\s*$")
    FRIENDLY_PATTERN = re.compile(r"^\s*friendly:\s*(\S+)\s*$")

    def __init__(self, command_output: Union[str, list[str]]):
        """Initialize the output parser.

        Args:
            command_output (Union[str, list[str]]): Raw tpm2_nvreadpublic output.
        """
        if isinstance(command_output, str):
            command_output = command_output.splitlines()
        self._indexes = self._parse(command_output)

    def _parse(self, lines: list[str]) -> list[TpmNvIndexInfo]:
        """Parse the output lines into NV index objects.

        Args:
            lines (list[str]): Output lines of tpm2_nvreadpublic.

        Returns:
            list[TpmNvIndexInfo]: One object per NV index in the output.
        """
        indexes = []
        index = None
        size = 0
        attributes: set[str] = set()
        in_attributes = False

        for line in lines:
            index_match = self.INDEX_PATTERN.match(line)
            if index_match:
                if index is not None:
                    indexes.append(TpmNvIndexInfo(index, size, attributes))
                index, size, attributes, in_attributes = int(index_match.group(1), 16), 0, set(), False
                continue
            if index is None:
                continue
            if line.strip() == "attributes:":
                in_attributes = True
                continue
            friendly_match = self.FRIENDLY_PATTERN.match(line)
            if in_attributes and friendly_match:
                attributes = {name.lower() for name in friendly_match.group(1).split("|") if name}
                in_attributes = False
                continue
            size_match = self.SIZE_PATTERN.match(line)
            if size_match:
                size = int(size_match.group(1))

        if index is not None:
            indexes.append(TpmNvIndexInfo(index, size, attributes))
        return indexes

    def get_indexes(self) -> list[TpmNvIndexInfo]:
        """Get all parsed NV indexes.

        Returns:
            list[TpmNvIndexInfo]: The NV indexes found in the output.
        """
        return self._indexes

    def get_index_info(self, index: int) -> Optional[TpmNvIndexInfo]:
        """Get the NV index with a given handle.

        Args:
            index (int): NV index handle as a number.

        Returns:
            Optional[TpmNvIndexInfo]: The NV index, or None if it is not in the output.
        """
        for info in self._indexes:
            if info.get_index() == index:
                return info
        return None
