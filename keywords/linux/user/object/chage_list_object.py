"""Object holding a user's password aging settings from 'chage -l'."""


class ChageListObject:
    """Password aging settings of one user, as reported by 'chage -l'."""

    def __init__(self):
        """Create an empty object; the output parser fills it in."""
        self.last_password_change = None
        self.password_expires = None
        self.password_inactive = None
        self.account_expires = None
        self.minimum_days = None
        self.maximum_days = None
        self.warning_days = None

    def set_last_password_change(self, last_password_change: str) -> None:
        """Set the date of the last password change.

        Args:
            last_password_change (str): Date of the last password change.
        """
        self.last_password_change = last_password_change

    def get_last_password_change(self) -> str:
        """Get the date of the last password change.

        Returns:
            str: Date of the last password change.
        """
        return self.last_password_change

    def set_password_expires(self, password_expires: str) -> None:
        """Set when the password expires.

        Args:
            password_expires (str): Password expiry date, or 'never'.
        """
        self.password_expires = password_expires

    def get_password_expires(self) -> str:
        """Get when the password expires.

        Returns:
            str: Password expiry date, or 'never'.
        """
        return self.password_expires

    def set_password_inactive(self, password_inactive: str) -> None:
        """Set when the password becomes inactive.

        Args:
            password_inactive (str): Password inactive date, or 'never'.
        """
        self.password_inactive = password_inactive

    def get_password_inactive(self) -> str:
        """Get when the password becomes inactive.

        Returns:
            str: Password inactive date, or 'never'.
        """
        return self.password_inactive

    def set_account_expires(self, account_expires: str) -> None:
        """Set when the account expires.

        Args:
            account_expires (str): Account expiry date, or 'never'.
        """
        self.account_expires = account_expires

    def get_account_expires(self) -> str:
        """Get when the account expires.

        Returns:
            str: Account expiry date, or 'never'.
        """
        return self.account_expires

    def set_minimum_days(self, minimum_days: int) -> None:
        """Set the minimum number of days between password changes.

        Args:
            minimum_days (int): Minimum days between password changes.
        """
        self.minimum_days = minimum_days

    def get_minimum_days(self) -> int:
        """Get the minimum number of days between password changes.

        Returns:
            int: Minimum days between password changes.
        """
        return self.minimum_days

    def set_maximum_days(self, maximum_days: int) -> None:
        """Set the maximum number of days between password changes.

        Args:
            maximum_days (int): Maximum days between password changes.
        """
        self.maximum_days = maximum_days

    def get_maximum_days(self) -> int:
        """Get the maximum number of days between password changes.

        Returns:
            int: Maximum days between password changes.
        """
        return self.maximum_days

    def set_warning_days(self, warning_days: int) -> None:
        """Set the number of days of warning before the password expires.

        Args:
            warning_days (int): Days of warning before the password expires.
        """
        self.warning_days = warning_days

    def get_warning_days(self) -> int:
        """Get the number of days of warning before the password expires.

        Returns:
            int: Days of warning before the password expires.
        """
        return self.warning_days

    def __str__(self) -> str:
        """Return a readable summary of the password aging settings.

        Returns:
            str: The settings as 'field=value' pairs.
        """
        return f"password_expires={self.password_expires}, password_inactive={self.password_inactive}, account_expires={self.account_expires}, minimum_days={self.minimum_days}, maximum_days={self.maximum_days}, warning_days={self.warning_days}"
