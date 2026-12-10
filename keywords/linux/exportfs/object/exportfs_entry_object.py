"""Object for one NFS export."""


class ExportfsEntryObject:
    """One path exported to one client."""

    def __init__(self, path: str, client: str, options: str) -> None:
        """Constructor.

        Args:
            path (str): Exported directory.
            client (str): Client the directory is exported to.
            options (str): Export options without parentheses.
        """
        self.path = path
        self.client = client
        self.options = options

    def get_path(self) -> str:
        """Getter for the exported directory.

        Returns:
            str: Exported directory.
        """
        return self.path

    def get_client(self) -> str:
        """Getter for the client.

        Returns:
            str: Client.
        """
        return self.client

    def get_options(self) -> str:
        """Getter for the export options.

        Returns:
            str: Comma separated options.
        """
        return self.options

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Path, client and options.
        """
        return f"{self.path} {self.client} ({self.options})"
