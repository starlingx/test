"""TPM NV index info object for LUKS passphrase in TPM validation."""


class TpmNvIndexInfo:
    """Represents the public part of a TPM NV index."""

    def __init__(self, index: int, size: int, attributes: set[str]):
        """Initialize the NV index info.

        Args:
            index (int): NV index handle as a number.
            size (int): Size of the NV index in bytes.
            attributes (set[str]): Friendly attribute names, for example ownerread and written.
        """
        self._index = index
        self._size = size
        self._attributes = attributes

    def get_index(self) -> int:
        """Get the NV index handle.

        Returns:
            int: NV index handle as a number.
        """
        return self._index

    def get_size(self) -> int:
        """Get the NV index size.

        Returns:
            int: Size in bytes.
        """
        return self._size

    def get_attributes(self) -> set[str]:
        """Get the NV index attributes.

        Returns:
            set[str]: Friendly attribute names in lower case.
        """
        return self._attributes

    def has_attribute(self, attribute: str) -> bool:
        """Check whether the NV index has an attribute.

        Args:
            attribute (str): Friendly attribute name, for example ownerread.

        Returns:
            bool: True if the attribute is set.
        """
        return attribute.lower() in self._attributes
