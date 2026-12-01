from unittest import mock

from framework.validation.validation import validate_equals, validate_str_contains
from keywords.base_keyword import BaseKeyword
from keywords.secret_argument_masker import SecretArgumentMasker

SECRET_ARGUMENT_MASK = SecretArgumentMasker.SECRET_ARGUMENT_MASK


class SampleKeywords(BaseKeyword):
    """Keyword class used to check what the keyword hook logs."""

    def login(self, user: str, password: str, timeout: int = 30) -> str:
        """Return the user so the call has a visible result.

        Args:
            user (str): User name.
            password (str): Password.
            timeout (int): Timeout in seconds.

        Returns:
            str: The user name.
        """
        return user


def sample_login(user: str, password: str, timeout: int = 30) -> None:
    """Plain function whose parameter names drive the masking.

    Args:
        user (str): User name.
        password (str): Password.
        timeout (int): Timeout in seconds.
    """


def test_positional_password_is_masked():
    """A password passed by position is replaced, other arguments are kept."""
    with mock.patch("framework.validation.validation.get_logger"):
        masked_args, masked_kwargs = SecretArgumentMasker().mask_arguments(sample_login, ("admin", "pw"), {})
        validate_equals(masked_args, ("admin", SECRET_ARGUMENT_MASK), "Positional password is masked and user is kept")
        validate_equals(masked_kwargs, {}, "No keyword arguments are added")


def test_keyword_password_is_masked():
    """A password passed by name is replaced, other arguments are kept."""
    with mock.patch("framework.validation.validation.get_logger"):
        masked_args, masked_kwargs = SecretArgumentMasker().mask_arguments(sample_login, (), {"user": "admin", "password": "pw", "timeout": 5})
        validate_equals(masked_args, (), "No positional arguments are added")
        validate_equals(masked_kwargs, {"user": "admin", "password": SECRET_ARGUMENT_MASK, "timeout": 5}, "Keyword password is masked and other arguments are kept")


def test_secret_like_names_are_masked():
    """Names ending with a secret word are masked, and names that only mention it stay visible."""
    secret_kwargs = {"remote_password": "a", "db_passwd": "b", "client_secret": "c", "syspass": "d", "key_passphrase": "e", "credentials": "f"}
    visible_kwargs = {"server": "g", "secret_name": "h", "secret_id": "i", "secret_type": "j", "secret_ref": "k"}
    with mock.patch("framework.validation.validation.get_logger"):
        _, masked_kwargs = SecretArgumentMasker().mask_arguments(sample_login, (), {**secret_kwargs, **visible_kwargs})
        validate_equals(masked_kwargs, {**{key: SECRET_ARGUMENT_MASK for key in secret_kwargs}, **visible_kwargs}, "Only secret-suffixed names are masked")


def test_keyword_log_never_contains_the_password():
    """The keyword hook logs the call without the password, and the keyword still gets it."""
    logger = mock.MagicMock()
    with mock.patch("keywords.base_keyword.get_logger", return_value=logger), mock.patch("framework.validation.validation.get_logger"):
        result = SampleKeywords().login("admin", "S3cr3t", timeout=5)

        logged_line = logger.log_keyword.call_args.args[0]
        validate_equals("S3cr3t" in logged_line, False, "Logged keyword call does not contain the password")
        validate_str_contains(logged_line, SECRET_ARGUMENT_MASK, "Logged keyword call shows the mask")
        validate_str_contains(logged_line, "admin", "Logged keyword call keeps the user name")
        validate_equals(result, "admin", "Keyword still receives the real password and returns the user")
