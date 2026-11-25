"""Keywords to stop a user's password and account from expiring."""

import shlex

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.user.object.chage_list_object import ChageListObject
from keywords.linux.user.object.chage_list_output import ChageListOutput

LOGIN_DEFS_PATH = "/etc/login.defs"


class PasswordExpiryKeywords(BaseKeyword):
    """Keywords to keep a user able to log in after the clock is moved forward."""

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the keywords with an SSH connection.

        Args:
            ssh_connection (SSHConnection): SSH connection to the host.
        """
        self.ssh_connection = ssh_connection

    def disable_password_expiry(self, user_name: str, max_days: int) -> None:
        """Stop the user's password from expiring and the account from going inactive or expiring.

        Runs 'chage -I -1', 'chage -M <max_days>' and 'chage -E -1'.

        Args:
            user_name (str): The user to update (e.g. "sysadmin").
            max_days (int): Maximum password age in days to set (e.g. 99999).
        """
        user = shlex.quote(user_name)
        for cmd in (f"chage -I -1 {user}", f"chage -M {max_days} {user}", f"chage -E -1 {user}"):
            self.ssh_connection.send_as_sudo(cmd)
            self.validate_success_return_code(self.ssh_connection)

    def is_password_expiry_disabled(self, user_name: str, max_days: int) -> bool:
        """Check whether the user's password and account already never expire.

        Args:
            user_name (str): The user to check (e.g. "sysadmin").
            max_days (int): Maximum password age in days that disable_password_expiry sets.

        Returns:
            bool: True if the password never expires or goes inactive, the account never expires, and the maximum age is max_days.
        """
        password_aging = self.get_password_aging(user_name)
        return password_aging.get_password_expires() == "never" and password_aging.get_password_inactive() == "never" and password_aging.get_account_expires() == "never" and password_aging.get_maximum_days() == max_days

    def is_login_defs_pass_max_days(self, max_days: int) -> bool:
        """Check whether /etc/login.defs already sets PASS_MAX_DAYS to max_days.

        Args:
            max_days (int): Maximum password age in days.

        Returns:
            bool: True if /etc/login.defs has a 'PASS_MAX_DAYS <max_days>' line.
        """
        self.ssh_connection.send(f"grep -qE {shlex.quote(f'^PASS_MAX_DAYS[[:space:]]+{max_days}$')} {LOGIN_DEFS_PATH}")
        return self.ssh_connection.get_return_code() == 0

    def set_login_defs_pass_max_days(self, max_days: int) -> None:
        """Set PASS_MAX_DAYS in /etc/login.defs, the default maximum password age.

        sed succeeds even when the file has no PASS_MAX_DAYS line, so the file is checked afterwards.

        Args:
            max_days (int): Maximum password age in days (e.g. 99999).

        Raises:
            KeywordException: If /etc/login.defs does not set PASS_MAX_DAYS to max_days after the change.
        """
        sed_script = f"s/^PASS_MAX_DAYS.*/PASS_MAX_DAYS {max_days}/"
        self.ssh_connection.send_as_sudo(f"sed -i {shlex.quote(sed_script)} {LOGIN_DEFS_PATH}")
        self.validate_success_return_code(self.ssh_connection)
        if not self.is_login_defs_pass_max_days(max_days):
            raise KeywordException(f"{LOGIN_DEFS_PATH} does not set 'PASS_MAX_DAYS {max_days}' after the change; it may have no PASS_MAX_DAYS line")

    def get_password_aging(self, user_name: str) -> ChageListObject:
        """Get the user's password aging settings with 'chage -l'.

        Args:
            user_name (str): The user to query (e.g. "sysadmin").

        Returns:
            ChageListObject: The user's password aging settings.
        """
        output = self.ssh_connection.send_as_sudo(f"chage -l {shlex.quote(user_name)}")
        self.validate_success_return_code(self.ssh_connection)
        return ChageListOutput(output).get_chage_list_object()
