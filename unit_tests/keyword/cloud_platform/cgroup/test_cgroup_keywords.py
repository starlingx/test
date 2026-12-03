"""Unit tests for the cgroup keywords that return parsed command output."""

from collections.abc import Iterator
from unittest.mock import NonCallableMagicMock, patch

import pytest

from keywords.cloud_platform.cgroup.cgroup_keywords import CgroupKeywords

PROMPT = "sysadmin@controller-0:~$"


@pytest.fixture(autouse=True)
def _silence_loggers() -> Iterator[None]:
    """Silence the loggers the keywords and the validation library write to, which need configuration to exist.

    Yields:
        None: for the duration of each test.
    """
    with patch("keywords.base_keyword.get_logger"), patch("keywords.cloud_platform.cgroup.cgroup_keywords.get_logger"), patch("framework.validation.validation.get_logger"):
        yield


@pytest.fixture
def ssh() -> NonCallableMagicMock:
    """Create a mocked SSH connection whose commands succeed.

    BaseKeyword wraps callable attributes, so a NonCallableMagicMock is used.

    Returns:
        NonCallableMagicMock: The mocked SSH connection with return code 0.
    """
    connection = NonCallableMagicMock()
    connection.get_return_code.return_value = 0
    return connection


@pytest.fixture
def keywords(ssh: NonCallableMagicMock) -> CgroupKeywords:
    """Create the keywords bound to the mocked SSH connection.

    Args:
        ssh (NonCallableMagicMock): The mocked SSH connection.

    Returns:
        CgroupKeywords: The keywords under test.
    """
    return CgroupKeywords(ssh)


def test_get_subtree_control_returns_controllers_without_prompt(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """Controller names are split and the prompt is not read as a controller.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["cpu io memory", PROMPT]
    output = keywords.get_subtree_control("/sys/fs/cgroup/x.slice")
    assert output.get_controllers() == ["cpu", "io", "memory"]
    ssh.send_as_sudo.assert_called_once_with("cat /sys/fs/cgroup/x.slice/cgroup.subtree_control")


def test_get_subtree_control_fails_when_the_command_fails(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """A failed cat is an error, not a list of words from the error message.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["cat: /x/cgroup.subtree_control: No such file or directory", PROMPT]
    ssh.get_return_code.return_value = 1
    with pytest.raises(AssertionError):
        keywords.get_subtree_control("/x")


def test_validate_subtree_controllers_passes_when_all_enabled_in_every_directory(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """Every expected controller is enabled in every directory.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["cpuset cpu io memory", PROMPT]
    keywords.validate_subtree_controllers(["/a", "/b"], ["cpuset", "memory"])
    assert ssh.send_as_sudo.call_count == 2


def test_validate_subtree_controllers_does_not_accept_cpuset_for_cpu(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """cpu is not enabled just because cpuset is.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["cpuset io memory", PROMPT]
    with pytest.raises(Exception, match="Validation Failed"):
        keywords.validate_subtree_controllers(["/a"], ["cpu"])


def test_validate_subtree_controllers_fails_when_a_controller_is_missing(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """A controller missing in the second directory fails the validation.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.side_effect = [["cpuset cpu", PROMPT], ["cpu", PROMPT]]
    with pytest.raises(Exception, match="Validation Failed"):
        keywords.validate_subtree_controllers(["/a", "/b"], ["cpuset"])


def test_list_directory_splits_columns_and_drops_prompt(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """Names printed in columns on one line are split, and the prompt is dropped.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["cgroup.controllers\t a.slice", "b.slice", PROMPT]
    assert keywords.list_directory("/k").get_names() == ["cgroup.controllers", "a.slice", "b.slice"]
    ssh.send_as_sudo.assert_called_once_with("ls -1 /k")


def test_list_directory_quotes_the_path(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """A path with a space is passed to ls as one argument.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = [PROMPT]
    keywords.list_directory("/a b")
    ssh.send_as_sudo.assert_called_once_with("ls -1 '/a b'")


def test_list_directory_fails_when_the_command_fails(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """A failed ls is an error, not a listing of words from the error message.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    ssh.send_as_sudo.return_value = ["ls: cannot access '/k': No such file or directory", PROMPT]
    ssh.get_return_code.return_value = 2
    with pytest.raises(AssertionError):
        keywords.list_directory("/k")


def test_get_pod_slices_combines_kubepods_and_qos_slices(keywords: CgroupKeywords, ssh: NonCallableMagicMock) -> None:
    """Pod slices are found directly under kubepods and one level down, and QoS slices are not counted.

    Args:
        keywords (CgroupKeywords): The keywords under test.
        ssh (NonCallableMagicMock): The mocked SSH connection.
    """
    listings = {
        "ls -1 /k/kubepods.slice": ["cgroup.max.depth\t kubepods-burstable.slice", "kubepods-pod1_a.slice", "kubepods-besteffort.slice", PROMPT],
        "ls -1 /k/kubepods.slice/kubepods-burstable.slice": ["kubepods-burstable-pod2_b.slice", PROMPT],
        "ls -1 /k/kubepods.slice/kubepods-besteffort.slice": [PROMPT],
    }
    ssh.send_as_sudo.side_effect = lambda command: listings[command]
    output = keywords.get_pod_slices("/k/kubepods.slice")
    assert output.get_pod_slice_names() == ["kubepods-pod1_a.slice", "kubepods-burstable-pod2_b.slice"]
