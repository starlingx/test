"""Unit tests for the LDAP group keywords in LdapKeywords, run against a mocked SSH connection."""

from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.linux.ldap.ldap_keywords import LdapKeywords

LDAP_ADMIN_PASSWORD = "ldap-admin-secret"
GROUP_NAME = "test-group"
USER_NAME = "test-user"


def build_ldap_keywords(return_codes: list[int]) -> LdapKeywords:
    """Build LdapKeywords on a mocked SSH connection that returns the given return codes in order.

    A non-callable mock is required because BaseKeyword.__getattribute__ wraps callable attributes with its
    keyword-logging hook. The first return code is consumed by the keyring lookup of the LDAP admin password.

    Args:
        return_codes (list[int]): return codes returned by successive get_return_code() calls.

    Returns:
        LdapKeywords: the keywords under test.
    """
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    ssh_connection.send.return_value = [LDAP_ADMIN_PASSWORD]
    ssh_connection.get_return_code.side_effect = return_codes
    return LdapKeywords(ssh_connection, "ansible-secret")


def get_search_command(keywords: LdapKeywords) -> str:
    """Get the ldapsearch command that was sent to the mocked SSH connection.

    Args:
        keywords (LdapKeywords): the keywords under test.

    Returns:
        str: the last command sent with send().
    """
    return keywords.ssh_connection.send.call_args.args[0]


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@pytest.mark.parametrize("search_return_code, expected", [(0, True), (1, False)])
def test_group_exists_in_ldap_follows_search_return_code(mock_base_logger, mock_logger, search_return_code, expected):
    """The group exists when the ldapsearch for its entry finds a dn."""
    keywords = build_ldap_keywords([0, search_return_code])

    assert keywords.group_exists_in_ldap(GROUP_NAME) is expected


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_group_exists_in_ldap_searches_the_group_entry(mock_base_logger, mock_logger):
    """The search is bound as ldapadmin and limited to the group branch and the group name."""
    keywords = build_ldap_keywords([0, 0])

    keywords.group_exists_in_ldap(GROUP_NAME)

    command = get_search_command(keywords)
    assert f"-w '{LDAP_ADMIN_PASSWORD}'" in command
    assert f"-b '{LdapKeywords.GROUP_BASE_DN}'" in command
    assert f"(&(objectClass=posixGroup)(cn={GROUP_NAME}))" in command


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_group_exists_in_ldap_quotes_the_group_name(mock_base_logger, mock_logger):
    """The group name is quoted for the shell, so it cannot add shell syntax to the command."""
    keywords = build_ldap_keywords([0, 1])

    keywords.group_exists_in_ldap("a b; reboot")

    assert "cn='a b; reboot'" in get_search_command(keywords)


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@pytest.mark.parametrize("search_return_code, expected", [(0, True), (1, False)])
def test_is_user_in_group_follows_search_return_code(mock_base_logger, mock_logger, search_return_code, expected):
    """The user is a member when the ldapsearch for the group with that memberUid finds a dn."""
    keywords = build_ldap_keywords([0, search_return_code])

    assert keywords.is_user_in_group(USER_NAME, GROUP_NAME) is expected


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_is_user_in_group_searches_group_and_member(mock_base_logger, mock_logger):
    """The search matches both the group name and the member uid, on the group branch."""
    keywords = build_ldap_keywords([0, 0])

    keywords.is_user_in_group(USER_NAME, GROUP_NAME)

    command = get_search_command(keywords)
    assert f"-b '{LdapKeywords.GROUP_BASE_DN}'" in command
    assert f"(&(objectClass=posixGroup)(cn={GROUP_NAME})(memberUid={USER_NAME}))" in command


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_is_user_in_group_quotes_user_and_group_names(mock_base_logger, mock_logger):
    """User and group names are quoted for the shell, so they cannot add shell syntax to the command."""
    keywords = build_ldap_keywords([0, 1])

    keywords.is_user_in_group("u; reboot", "g; reboot")

    command = get_search_command(keywords)
    assert "cn='g; reboot'" in command
    assert "memberUid='u; reboot'" in command


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_create_group_skips_creation_when_group_exists(mock_base_logger, mock_logger):
    """An existing group is left alone, and ldapaddgroup is not run."""
    keywords = build_ldap_keywords([0, 0])

    keywords.create_group(GROUP_NAME)

    keywords.ssh_connection.send_as_sudo.assert_not_called()


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_create_group_creates_missing_group(mock_base_logger, mock_logger):
    """A missing group is created with ldapaddgroup, and the return code is validated."""
    keywords = build_ldap_keywords([0, 1, 0])

    keywords.create_group(GROUP_NAME)

    keywords.ssh_connection.send_as_sudo.assert_called_once_with(f"ldapaddgroup {GROUP_NAME}")


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_create_group_fails_when_creation_fails(mock_base_logger, mock_logger):
    """A failing ldapaddgroup on a missing group still fails the keyword."""
    keywords = build_ldap_keywords([0, 1, 1])

    with pytest.raises(AssertionError, match="Return code was 1"):
        keywords.create_group(GROUP_NAME)


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_add_user_to_group_skips_when_already_member(mock_base_logger, mock_logger):
    """A user that is already in the group is not added again."""
    keywords = build_ldap_keywords([0, 0])

    keywords.add_user_to_group(USER_NAME, GROUP_NAME)

    keywords.ssh_connection.send_as_sudo.assert_not_called()


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_add_user_to_group_adds_missing_member(mock_base_logger, mock_logger):
    """A user that is not in the group is added with ldapaddusertogroup, and the return code is validated."""
    keywords = build_ldap_keywords([0, 1, 0])

    keywords.add_user_to_group(USER_NAME, GROUP_NAME)

    keywords.ssh_connection.send_as_sudo.assert_called_once_with(f"ldapaddusertogroup {USER_NAME} {GROUP_NAME}")


@patch("keywords.linux.ldap.ldap_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_add_user_to_group_fails_when_add_fails(mock_base_logger, mock_logger):
    """A failing ldapaddusertogroup for a non-member still fails the keyword."""
    keywords = build_ldap_keywords([0, 1, 1])

    with pytest.raises(AssertionError, match="Return code was 1"):
        keywords.add_user_to_group(USER_NAME, GROUP_NAME)
