class DcManagerSubcloudErrorsObject:
    """Represents the error recorded by dcmanager for the last failed operation of a subcloud.

    This is the output of 'dcmanager subcloud errors <subcloud name>', which prints the
    free-form error description text instead of a table, for example:

        Timeout occurred while backing-up subcloud subcloud1

    When dcmanager has no error recorded, it prints 'No errors present'.
    """

    NO_ERRORS_MESSAGE = "No errors present"

    def __init__(self, error_description: str):
        """Constructor for the DcManagerSubcloudErrorsObject class.

        Args:
            error_description (str): The error text printed by 'dcmanager subcloud errors'.
        """
        self.error_description: str = error_description

    def get_error_description(self) -> str:
        """Getter for the error description.

        Returns:
            str: The error text recorded by dcmanager.
        """
        return self.error_description

    def set_error_description(self, error_description: str) -> None:
        """Setter for the error description.

        Args:
            error_description (str): The error text recorded by dcmanager.
        """
        self.error_description = error_description

    def has_errors(self) -> bool:
        """Check whether dcmanager has an error recorded.

        Returns:
            bool: True if an error is recorded, False if dcmanager reports no errors.
        """
        return self.error_description != DcManagerSubcloudErrorsObject.NO_ERRORS_MESSAGE

    def __str__(self) -> str:
        """Human-readable representation.

        Returns:
            str: The error description.
        """
        return f"DcManagerSubcloudErrorsObject(error_description='{self.error_description}')"
