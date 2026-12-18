"""Parser for the output of 'chage -l <user>'."""

from typing import Union

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.user.object.chage_list_object import ChageListObject

LAST_PASSWORD_CHANGE = "Last password change"
PASSWORD_EXPIRES = "Password expires"
PASSWORD_INACTIVE = "Password inactive"
ACCOUNT_EXPIRES = "Account expires"
MINIMUM_DAYS = "Minimum number of days between password change"
MAXIMUM_DAYS = "Maximum number of days between password change"
WARNING_DAYS = "Number of days of warning before password expires"


class ChageListOutput:
    """Parses 'chage -l' output into a ChageListObject."""

    def __init__(self, chage_output: Union[str, list]):
        """Parse the 'Label : value' lines of 'chage -l' output.

        Lines that are not one of the known labels (for example a sudo password
        prompt) are ignored.

        Args:
            chage_output (Union[str, list]): Raw output of 'chage -l <user>'.

        Raises:
            KeywordException: If the output has none of the expected 'chage -l' fields.
        """
        lines = chage_output if isinstance(chage_output, list) else chage_output.splitlines()
        values = {}
        for line in lines:
            if ":" not in line:
                continue
            label, value = line.split(":", 1)
            values[label.strip()] = value.strip()

        if MAXIMUM_DAYS not in values:
            raise KeywordException(f"Unexpected 'chage -l' output, no '{MAXIMUM_DAYS}' field: {lines}")

        self.chage_list_object = ChageListObject()
        self.chage_list_object.set_last_password_change(values.get(LAST_PASSWORD_CHANGE))
        self.chage_list_object.set_password_expires(values.get(PASSWORD_EXPIRES))
        self.chage_list_object.set_password_inactive(values.get(PASSWORD_INACTIVE))
        self.chage_list_object.set_account_expires(values.get(ACCOUNT_EXPIRES))
        self.chage_list_object.set_minimum_days(int(values[MINIMUM_DAYS]) if values.get(MINIMUM_DAYS, "").lstrip("-").isdigit() else None)
        self.chage_list_object.set_maximum_days(int(values[MAXIMUM_DAYS]) if values[MAXIMUM_DAYS].lstrip("-").isdigit() else None)
        self.chage_list_object.set_warning_days(int(values[WARNING_DAYS]) if values.get(WARNING_DAYS, "").lstrip("-").isdigit() else None)

    def get_chage_list_object(self) -> ChageListObject:
        """Get the parsed password aging settings.

        Returns:
            ChageListObject: The user's password aging settings.
        """
        return self.chage_list_object
