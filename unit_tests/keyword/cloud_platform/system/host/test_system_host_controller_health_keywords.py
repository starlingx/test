"""Unit tests for the controller health precondition."""

from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.system.host.system_host_controller_health_keywords import SystemHostControllerHealthKeywords

HOST_LIST_KEYWORDS = "keywords.cloud_platform.system.host.system_host_controller_health_keywords.SystemHostListKeywords"


def build_controller(host_name: str, is_healthy: bool) -> MagicMock:
    """Build a mocked controller host.

    Args:
        host_name (str): the host name of the controller.
        is_healthy (bool): whether the controller is unlocked, enabled and available.

    Returns:
        MagicMock: the mocked controller.
    """
    controller = MagicMock()
    controller.get_host_name.return_value = host_name
    controller.get_administrative.return_value = "unlocked" if is_healthy else "locked"
    controller.get_operational.return_value = "enabled"
    controller.get_availability.return_value = "available"
    controller.is_host_healthy.return_value = is_healthy
    return controller


@pytest.fixture(autouse=True)
def mock_loggers():
    """Replace the loggers, which need a logger configuration that unit tests do not have."""
    with patch("keywords.cloud_platform.system.host.system_host_controller_health_keywords.get_logger"), patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"):
        yield


def test_healthy_controllers_pass():
    """Two unlocked, enabled and available controllers pass the check."""
    with patch(HOST_LIST_KEYWORDS) as host_list_keywords:
        host_list_keywords.return_value.get_controllers.return_value = [build_controller("controller-0", True), build_controller("controller-1", True)]
        SystemHostControllerHealthKeywords(NonCallableMagicMock(spec=SSHConnection)).validate_controllers_healthy()


def test_a_locked_controller_fails_the_check():
    """A controller that is not healthy stops the test before anything is taken down."""
    with patch(HOST_LIST_KEYWORDS) as host_list_keywords:
        host_list_keywords.return_value.get_controllers.return_value = [build_controller("controller-0", True), build_controller("controller-1", False)]
        with pytest.raises(Exception):
            SystemHostControllerHealthKeywords(NonCallableMagicMock(spec=SSHConnection)).validate_controllers_healthy()
