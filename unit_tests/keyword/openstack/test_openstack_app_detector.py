"""Unit tests for finding the OpenStack application name without failing on a lab that has none."""

from unittest.mock import MagicMock, patch

import pytest

from keywords.openstack.connection.openstack_app_detector import OpenStackAppDetector

SYSTEM_APPLICATION_LIST_KEYWORDS = "keywords.openstack.connection.openstack_app_detector.SystemApplicationListKeywords"
DETECTOR_LOGGER = "keywords.openstack.connection.openstack_app_detector.get_logger"


def make_application_list(names: list) -> MagicMock:
    """Make a SystemApplicationListKeywords mock that lists applications by name.

    Args:
        names (list): Application names.

    Returns:
        MagicMock: Mock of the SystemApplicationListKeywords class.
    """
    applications = []
    for name in names:
        application = MagicMock()
        application.get_application.return_value = name
        applications.append(application)
    keywords_class = MagicMock()
    keywords_class.return_value.get_system_application_list.return_value.get_applications.return_value = applications
    return keywords_class


def find_with_applications(names: list) -> object:
    """Run find_openstack_app_name on a lab with the given applications, with an empty cache that is restored afterwards.

    Args:
        names (list): Application names on the lab.

    Returns:
        object: What find_openstack_app_name returned.
    """
    with patch.object(OpenStackAppDetector, "_cached_app_name", ""), patch(SYSTEM_APPLICATION_LIST_KEYWORDS, make_application_list(names)), patch(DETECTOR_LOGGER):
        return OpenStackAppDetector.find_openstack_app_name(MagicMock())


def test_find_returns_the_openstack_application() -> None:
    """Verify the application whose name contains 'openstack' is found."""
    assert find_with_applications(["cert-manager", "stx-openstack"]) == "stx-openstack"


def test_find_returns_none_without_openstack() -> None:
    """Verify a lab without an OpenStack application gives None, not an error."""
    assert find_with_applications(["cert-manager", "nginx-ingress-controller"]) is None


def test_get_still_raises_without_openstack() -> None:
    """Verify get_openstack_app_name keeps raising when there is no OpenStack application."""
    with patch.object(OpenStackAppDetector, "_cached_app_name", ""), patch(SYSTEM_APPLICATION_LIST_KEYWORDS, make_application_list(["cert-manager"])), patch(DETECTOR_LOGGER):
        with pytest.raises(RuntimeError):
            OpenStackAppDetector.get_openstack_app_name(MagicMock())


def test_tests_leave_the_cache_unchanged() -> None:
    """Verify finding an application does not leave its name cached for later tests."""
    before = OpenStackAppDetector._cached_app_name
    find_with_applications(["stx-openstack"])
    assert OpenStackAppDetector._cached_app_name == before
