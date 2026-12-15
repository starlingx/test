from keywords.cloud_platform.dcmanager.objects.dcmanager_subcloud_errors_object import DcManagerSubcloudErrorsObject


class DcManagerSubcloudErrorsOutput:
    """Parses the output of the 'dcmanager subcloud errors <subcloud name>' command.

    The command prints the error description as plain text, so the whole output
    becomes the single error description of the subcloud.
    """

    def __init__(self, dcmanager_subcloud_errors_output: str | list):
        """Constructor for the DcManagerSubcloudErrorsOutput class.

        Args:
            dcmanager_subcloud_errors_output (str | list): Raw output of the command, as a string or a list of lines.
        """
        if isinstance(dcmanager_subcloud_errors_output, list):
            lines = [str(line).strip() for line in dcmanager_subcloud_errors_output]
        else:
            lines = [line.strip() for line in str(dcmanager_subcloud_errors_output).splitlines()]
        error_description = "\n".join(line for line in lines if line)
        self.dcmanager_subcloud_errors_object = DcManagerSubcloudErrorsObject(error_description)

    def get_dcmanager_subcloud_errors_object(self) -> DcManagerSubcloudErrorsObject:
        """Get the parsed errors object.

        Returns:
            DcManagerSubcloudErrorsObject: The error recorded by dcmanager for the subcloud.
        """
        return self.dcmanager_subcloud_errors_object

    def has_errors(self) -> bool:
        """Check whether dcmanager has an error recorded for the subcloud.

        Returns:
            bool: True if an error is recorded, False if dcmanager reports no errors.
        """
        return self.dcmanager_subcloud_errors_object.has_errors()

    def has_error_containing(self, expected_text: str) -> bool:
        """Check whether the recorded error contains a given text.

        Args:
            expected_text (str): Text expected inside the error description.

        Returns:
            bool: True if the error description contains the text.
        """
        return expected_text in self.dcmanager_subcloud_errors_object.get_error_description()
