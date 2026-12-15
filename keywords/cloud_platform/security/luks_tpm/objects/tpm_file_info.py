"""File info object for the TPM owner auth file."""


class TpmFileInfo:
    """Represents the permissions, owner and size of a file."""

    def __init__(self, permissions: str, owner: str, group: str, size: int):
        """Initialize the file info.

        Args:
            permissions (str): Octal permissions, for example 400.
            owner (str): File owner.
            group (str): File group.
            size (int): File size in bytes.
        """
        self._permissions = permissions
        self._owner = owner
        self._group = group
        self._size = size

    def get_permissions(self) -> str:
        """Get the octal permissions.

        Returns:
            str: Octal permissions.
        """
        return self._permissions

    def get_owner(self) -> str:
        """Get the file owner.

        Returns:
            str: File owner.
        """
        return self._owner

    def get_group(self) -> str:
        """Get the file group.

        Returns:
            str: File group.
        """
        return self._group

    def get_size(self) -> int:
        """Get the file size.

        Returns:
            int: Size in bytes.
        """
        return self._size
