"""Unit tests for WebDriverCore.get_all_elements_attribute and WebActionGetAttribute."""

from typing import List, Optional

from pytest import MonkeyPatch

from config.configuration_file_locations_manager import ConfigurationFileLocationsManager
from config.configuration_manager import ConfigurationManager
from framework.web import webdriver_core as webdriver_core_module
from framework.web.action.web_action import WebAction
from framework.web.action.web_action_get_attribute import WebActionGetAttribute
from framework.web.condition.web_condition import WebCondition
from framework.web.web_locator import WebLocator
from framework.web.webdriver_core import WebDriverCore
from unit_tests.framework.web.mock_web_condition import MockWebCondition


class FakeElement:
    """Fake web element exposing a fixed set of attributes."""

    def __init__(self, attributes: dict):
        """Initialize the fake element.

        Args:
            attributes (dict): Attribute names mapped to their values.
        """
        self.attributes = attributes

    def get_attribute(self, name: str) -> Optional[str]:
        """Return the attribute value, or None when it is absent.

        Args:
            name (str): Attribute name.

        Returns:
            Optional[str]: Attribute value, or None if not present.
        """
        return self.attributes.get(name)


class FakeWebActionExecutor:
    """Fake action executor that records how it was used."""

    instances = []
    result = ["legend-a", "legend-b"]

    def __init__(self, action: WebAction):
        """Initialize the fake executor and register it for later inspection.

        Args:
            action (WebAction): Action the executor was built with.
        """
        self.action = action
        self.mass_action_calls = []
        FakeWebActionExecutor.instances.append(self)

    def execute_mass_action(self, *args: object) -> List[str]:
        """Record the call and return the fixed result.

        Args:
            *args (object): Arguments passed to the mass action.

        Returns:
            List[str]: The fixed list of values.
        """
        self.mass_action_calls.append(args)
        return FakeWebActionExecutor.result

    def execute_action(self, *args: object) -> None:
        """Fail the test because the single-element path must not be used.

        Args:
            *args (object): Unused arguments.

        Raises:
            AssertionError: Always.
        """
        raise AssertionError("execute_action must not be called")


class FakeDriver:
    """Fake Selenium driver whose find_elements returns a fixed list of elements."""

    def __init__(self, elements: List[FakeElement]):
        """Initialize the fake driver.

        Args:
            elements (List[FakeElement]): Elements returned by every find_elements call.
        """
        self.elements = elements
        self.find_elements_calls = []

    def find_elements(self, by: str, locator: str) -> List[FakeElement]:
        """Record the lookup and return the fixed elements.

        Args:
            by (str): Locator strategy.
            locator (str): Locator value.

        Returns:
            List[FakeElement]: The fixed elements.
        """
        self.find_elements_calls.append((by, locator))
        return self.elements


def build_locator() -> WebLocator:
    """Build a locator used across the tests.

    Returns:
        WebLocator: An XPath locator.
    """
    return WebLocator("//div[@data-test-subj]", "xpath")


class TestWebActionGetAttribute:
    """Tests for WebActionGetAttribute."""

    def test_perform_action_returns_attribute_value(self):
        """The requested attribute value of the element is returned."""
        action = WebActionGetAttribute(None, build_locator())
        element = FakeElement({"data-test-subj": "legend-a"})
        assert action.perform_action(element, "data-test-subj") == "legend-a"

    def test_perform_action_returns_none_for_missing_attribute(self):
        """None is returned when the element does not have the attribute."""
        action = WebActionGetAttribute(None, build_locator())
        element = FakeElement({"data-test-subj": "legend-a"})
        assert action.perform_action(element, "missing-attribute") is None


class TestWebDriverCoreGetAllElementsAttribute:
    """Tests for WebDriverCore.get_all_elements_attribute."""

    def test_runs_mass_action_and_returns_executor_result(self, monkeypatch: MonkeyPatch) -> None:
        """A GetAttribute action is run as a mass action and the executor result is returned.

        Args:
            monkeypatch (MonkeyPatch): Used to replace the action executor class.
        """
        FakeWebActionExecutor.instances = []
        monkeypatch.setattr(webdriver_core_module, "WebActionExecutor", FakeWebActionExecutor)

        core = WebDriverCore.__new__(WebDriverCore)
        core.driver = object()
        locator = build_locator()
        conditions: List[WebCondition] = [MockWebCondition()]

        result = core.get_all_elements_attribute(locator, "data-test-subj", conditions)

        assert result == ["legend-a", "legend-b"]
        assert len(FakeWebActionExecutor.instances) == 1
        executor = FakeWebActionExecutor.instances[0]
        assert isinstance(executor.action, WebActionGetAttribute)
        assert executor.action.get_web_locator() is locator
        assert executor.action.get_conditions() is conditions
        assert executor.action.get_webdriver() is core.driver
        assert executor.mass_action_calls == [("data-test-subj",)]

    def test_real_executor_reads_every_element_in_dom_order(self) -> None:
        """With the real executor, every element is read in order and a missing attribute gives None.

        No condition is passed, so the executor completes on the first attempt and never sleeps or retries.
        """
        ConfigurationManager.load_configs(ConfigurationFileLocationsManager())

        elements = [
            FakeElement({"data-test-subj": "legend-a"}),
            FakeElement({}),
            FakeElement({"data-test-subj": "legend-c"}),
        ]
        driver = FakeDriver(elements)
        core = WebDriverCore.__new__(WebDriverCore)
        core.driver = driver
        locator = build_locator()

        result = core.get_all_elements_attribute(locator, "data-test-subj")

        assert result == ["legend-a", None, "legend-c"]
        assert driver.find_elements_calls == [(locator.get_by(), locator.get_locator())]

    def test_real_executor_returns_empty_list_when_nothing_matches(self) -> None:
        """With the real executor and no conditions, no match returns an empty list after a single lookup.

        No condition is passed, so the executor completes on the first attempt and never sleeps or retries.
        """
        ConfigurationManager.load_configs(ConfigurationFileLocationsManager())

        driver = FakeDriver([])
        core = WebDriverCore.__new__(WebDriverCore)
        core.driver = driver
        locator = build_locator()

        result = core.get_all_elements_attribute(locator, "data-test-subj")

        assert result == []
        assert len(driver.find_elements_calls) == 1
