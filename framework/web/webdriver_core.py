import time
from typing import List, Optional

import selenium
from framework.logging.automation_logger import get_logger
from framework.web.action.web_action_click import WebActionClick
from framework.web.action.web_action_click_js import WebActionClickJs
from framework.web.action.web_action_get_attribute import WebActionGetAttribute
from framework.web.action.web_action_get_text import WebActionGetText
from framework.web.action.web_action_hover import WebActionHover
from framework.web.action.web_action_send_keys import WebActionSendKeys
from framework.web.action.web_action_set_text import WebActionSetText
from framework.web.action.web_action_set_text_js import WebActionSetTextJs
from framework.web.condition.web_condition import WebCondition
from framework.web.condition.web_condition_element_visible import WebConditionElementVisible
from framework.web.condition.web_condition_text_equals import WebConditionTextEquals
from framework.web.web_action_executor import WebActionExecutor
from framework.web.web_locator import WebLocator
from selenium import webdriver

from config.configuration_manager import ConfigurationManager


class WebDriverCore:
    """
    This class is a wrapper around the Web Driver object used to perform operations on a Web Page.
    """

    def __init__(self):
        """
        Constructor which will instantiate the driver object.

        """
        chrome_options = selenium.webdriver.chrome.options.Options()
        chrome_options.add_argument("--ignore-certificate-errors")
        web_config = ConfigurationManager.get_web_config()
        if web_config.get_run_headless():
            chrome_options.add_argument("--headless")
            if web_config.get_window_size():
                chrome_options.add_argument(f"--window-size={web_config.get_window_size()}")
        if web_config.get_start_maximized():
            chrome_options.add_argument("--start-maximized")
        self.driver = webdriver.Chrome(options=chrome_options)

    def close(self) -> None:
        """
        Close the WebDriver and browser window.

        Returns: None

        """
        self.driver.close()

    def quit(self) -> None:
        """
        Quit the WebDriver

        Returns: None

        """
        self.driver.quit()

    def navigate_to_url(self, url: str, conditions: List[WebCondition] = []) -> None:
        """
        This function will navigate to the specified url.

        The navigation will get retried if until one of the conditions is met (or we time out).

        Args:
            url (str): URL to navigate to.
            conditions (List[WebCondition]): Conditions for successful navigation to this URL.

        Returns: None

        """
        is_navigation_success = False
        if len(conditions) == 0:
            is_navigation_success = True

        timeout = time.time() + 60
        poll_interval = 2
        max_reloads = 3
        reload_count = 0

        try:
            self.driver.get(url)
        except Exception as e:
            if "ERR_CONNECTION_REFUSED" not in str(e):
                raise

        while not is_navigation_success and time.time() < timeout:
            for condition in conditions:
                if condition.is_condition_satisfied(self.driver):
                    get_logger().log_debug(f"Condition Satisfied: {condition}")
                    is_navigation_success = True

            if not is_navigation_success:
                time.sleep(poll_interval)
                reload_count += 1
                if reload_count % max_reloads == 0:
                    get_logger().log_debug(f"Failed to load page with URL: {url}")
                    get_logger().log_debug(f"Reload page after {reload_count} failed checks")
                    try:
                        self.driver.get(url)
                    except Exception as e:
                        if "ERR_CONNECTION_REFUSED" not in str(e):
                            raise

        if is_navigation_success:
            get_logger().log_debug(f"Navigation to {url} successful.")
        else:
            raise Exception(f"Page {url} failed to load after 60 seconds.")

    def click(self, locator: WebLocator, conditions: List[WebCondition] = []) -> None:
        """
        Click on the target element

        Args:
            locator (WebLocator): The locator of the element that we want to click on.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        action = WebActionClick(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action()

    def click_js(self, locator: WebLocator, conditions: List[WebCondition] = []) -> None:
        """
        Click on the target element using JavaScript

        Args:
            locator (WebLocator): The locator of the element that we want to click on.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        action = WebActionClickJs(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action()

    def hover(self, locator: WebLocator, conditions: List[WebCondition] = []) -> None:
        """
        Hover on the target element

        Args:
            locator (WebLocator): The locator of the element that we want to hover on.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        action = WebActionHover(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action()

    def send_keys(self, locator: WebLocator, keys: str, conditions: List[WebCondition] = []) -> None:
        """
        Sends Keys directly to a WebElement. SendText should be favored wherever it can be used.

        Args:
            locator (WebLocator): The locator of the element that we want to set the text of.
            keys (str): The keys that we want to send
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        action = WebActionSendKeys(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action(keys)

    def set_text(self, locator: WebLocator, text: str, conditions: List[WebCondition] = []) -> None:
        """
        Clears the text content of the element, then sets the text of the element.

        Args:
            locator (WebLocator): The locator of the element that we want to set the text of.
            text (str): The text that we want to set.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        conditions_clone = [condition for condition in conditions]
        conditions_clone.append(WebConditionTextEquals(locator, text))
        action = WebActionSetText(self.driver, locator, conditions_clone)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action(text)

    def set_text_js(self, locator: WebLocator, text: str, conditions: List[WebCondition] = []) -> None:
        """
        Sets the value of the element using JavaScript, then validates the value equals the text.

        Use this instead of set_text for framework-managed inputs and textareas where
        incremental key entry races with the component's re-render and scrambles the
        value (characters land out of order). The value is set atomically and native
        input and change events are dispatched so the component registers the change.

        Args:
            locator (WebLocator): The locator of the element that we want to set the value of.
            text (str): The text that we want to set.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns: None

        """
        conditions_clone = [condition for condition in conditions]
        conditions_clone.append(WebConditionTextEquals(locator, text))
        action = WebActionSetTextJs(self.driver, locator, conditions_clone)
        action_executor = WebActionExecutor(action)
        action_executor.execute_action(text)

    def get_text(self, locator: WebLocator, conditions: List[WebCondition] = []) -> str:
        """
        Gets the Text content of the element

        Args:
            locator (WebLocator): The locator of the element from which we want to get the text contents.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns:
            str:

        """
        action = WebActionGetText(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        return action_executor.execute_action()

    def get_all_elements_text(self, locator: WebLocator, conditions: List[WebCondition] = []) -> List[str]:
        """
        Gets the text content of all the elements that are matching the locator.

        Args:
            locator (WebLocator): A locator that matches multiple elements from which we want to get the text.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns:
            List[str]:

        """
        action = WebActionGetText(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        return action_executor.execute_mass_action()

    def get_current_url(self) -> str:
        """
        Get the current URL of the browser.

        Returns:
            str: Current URL
        """
        return self.driver.current_url

    def navigate_back(self) -> None:
        """
        Navigate the browser back one entry in its history (equivalent to the browser Back button).

        Returns: None

        """
        get_logger().log_debug("Navigating browser back one history entry")
        self.driver.back()

    def navigate_forward(self) -> None:
        """
        Navigate the browser forward one entry in its history (equivalent to the browser Forward button).

        Returns: None

        """
        get_logger().log_debug("Navigating browser forward one history entry")
        self.driver.forward()

    def get_current_window_handle(self) -> str:
        """
        Get the handle of the currently focused browser window/tab.

        Returns:
            str: The current window handle.

        """
        return self.driver.current_window_handle

    def get_window_handle_count(self) -> int:
        """
        Get the number of open browser windows/tabs.

        Useful as the baseline for WebConditionNewWindowOpened before triggering a window.open action.

        Returns:
            int: The number of open window handles.

        """
        return len(self.driver.window_handles)

    def switch_to_latest_window(self) -> None:
        """
        Switch the browser focus to the most recently opened window/tab (the last handle).

        Returns: None

        """
        self.driver.switch_to.window(self.driver.window_handles[-1])

    def switch_to_window_handle(self, handle: str) -> None:
        """
        Switch the browser focus to the window/tab with the given handle.

        Args:
            handle (str): The window handle to switch to.

        Returns: None

        """
        self.driver.switch_to.window(handle)

    def close_current_tab_and_switch_to_first(self) -> None:
        """
        Close the currently focused browser tab and switch focus to the first tab.

        Returns: None

        """
        self.driver.close()
        self.driver.switch_to.window(self.driver.window_handles[0])

    def get_attribute(self, locator: WebLocator, attribute_name: str, conditions: List[WebCondition] = []) -> str:
        """
        Gets the value of the specified attribute from the element.

        Args:
            locator (WebLocator): The locator of the element.
            attribute_name (str): The name of the attribute to retrieve.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns:
            str: The attribute value, or None if not present.

        """
        action = WebActionGetAttribute(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        return action_executor.execute_action(attribute_name)

    def get_all_elements_attribute(self, locator: WebLocator, attribute_name: str, conditions: List[WebCondition] = []) -> List[Optional[str]]:
        """
        Gets the value of the specified attribute from all the elements that are matching the locator.

        Args:
            locator (WebLocator): A locator that matches multiple elements from which we want to get the attribute.
            attribute_name (str): The name of the attribute to retrieve.
            conditions (List[WebCondition]): Conditions that must be satisfied for the Action to be declared successful.

        Returns:
            List[Optional[str]]: The attribute value of each matching element, in DOM order. An entry is None if the element does not have the attribute.
            The list is empty if no element matches.

        Note:
            The elements are looked up once per attempt. If no element matches and no conditions are given, an empty list is returned immediately
            without waiting. If conditions are given and none of them is satisfied, the lookup is retried until the action times out, and then an
            exception is raised. Callers that need the elements to be present should pass a condition that waits for them, or validate the
            length of the returned list.

        """
        action = WebActionGetAttribute(self.driver, locator, conditions)
        action_executor = WebActionExecutor(action)
        return action_executor.execute_mass_action(attribute_name)

    def refresh(self) -> None:
        """
        Refresh the current page.

        Returns: None

        """
        self.driver.refresh()

    def is_exists(self, locator: WebLocator) -> bool:
        """
        Checks for existence of the locator.

        Args:
            locator (WebLocator): the locator

        Returns:
            bool: Returns True if the element exists, False otherwise
        """
        element_is_displayed = WebConditionElementVisible(locator)
        return element_is_displayed.is_condition_satisfied(self.driver)

    def is_condition_satisfied(self, condition: WebCondition) -> bool:
        """
        Checks if the specified WebCondition is satisfied or not.

        Args:
            condition (WebCondition): the condition

        Returns:
            bool: Returns True if the condition is satisfied, False otherwise
        """
        is_condition = condition.is_condition_satisfied(self.driver)
        return is_condition

    def wait_for_condition(self, conditions: List[WebCondition], timeout: int = 30) -> None:
        """Wait until ALL conditions are satisfied, polling with progressive sleep.

        This is a standalone polling wait that is NOT tied to any action. Use it
        when a page object needs to wait for DOM state changes that happen as a
        secondary effect (e.g., widget data loading after a navigation click has
        already returned).

        Args:
            conditions (List[WebCondition]): Conditions that must ALL be satisfied.
            timeout (int): Maximum seconds to wait. Defaults to 30.

        Raises:
            TimeoutError: If conditions are not all satisfied within timeout.
        """
        if not conditions:
            return

        progressive_sleep = 0.5
        progressive_sleep_increment = 0.5
        progressive_sleep_cap = 2.0
        deadline = time.time() + timeout
        max_attempts = max(1, int(timeout / progressive_sleep) + 10)

        for _ in range(max_attempts):
            all_satisfied = all(condition.is_condition_satisfied(self.driver) for condition in conditions)
            if all_satisfied:
                get_logger().log_debug(f"All {len(conditions)} condition(s) satisfied")
                return

            if time.time() >= deadline:
                break

            time.sleep(progressive_sleep)
            progressive_sleep = min(progressive_sleep + progressive_sleep_increment, progressive_sleep_cap)

        unsatisfied = [str(c) for c in conditions if not c.is_condition_satisfied(self.driver)]
        raise TimeoutError(f"wait_for_condition timed out after {timeout}s. " f"Unsatisfied: {unsatisfied}")

    def clear_text(self, locator: WebLocator) -> None:
        """Clear text from an input field using select-all + delete.

        Standard Selenium .clear() does not work reliably on React-managed
        inputs. This method uses CTRL+A followed by DELETE which works
        across all input types.

        Args:
            locator (WebLocator): The locator of the input element to clear.
        """
        self.send_keys(locator, selenium.webdriver.Keys.CONTROL + "a")
        self.send_keys(locator, selenium.webdriver.Keys.DELETE)

    def switch_to_window(self, index: int) -> None:
        """
        Switch the browser focus to the window at the given index.

        Args:
            index (int): Zero-based index of the window handle to switch to.

        Returns: None

        """
        self.driver.switch_to.window(self.driver.window_handles[index])

    def set_window_size(self, width: int, height: int) -> None:
        """
        Set the browser window size.

        This is useful for validating responsive UI behavior and ensuring
        consistent browser dimensions during automation testing.

        Args:
            width (int): Window width in pixels.
            height (int): Window height in pixels.

        Returns:
            None
        """
        self.driver.set_window_size(width, height)

