from typing import Optional, Type

from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.server.power_keywords_implementation import PowerKeywordsImplementation


class PowerKeywords(BaseKeyword):
    """Public interface for generic power keywords.

    The actual logic lives in :class:`PowerKeywordsImplementation` (or a
    subclass of it). This class is the stable entry point that callers
    use; it forwards each public method to the active implementation.

    External users can swap in a custom implementation by
    calling :meth:`set_implementation_class` with a subclass of
    :class:`PowerKeywordsImplementation`.
    """

    implementation_class: Type[PowerKeywordsImplementation] = PowerKeywordsImplementation

    @classmethod
    def set_implementation_class(cls, implementation_class: Optional[Type[PowerKeywordsImplementation]]) -> None:
        """Register the implementation class to use for power keywords.

        Args:
            implementation_class (Optional[Type[PowerKeywordsImplementation]]):
                A subclass of :class:`PowerKeywordsImplementation` to use
                for new :class:`PowerKeywords` instances, or ``None`` to
                fall back to the StarlingX default.

        Raises:
            TypeError: If ``implementation_class`` is not ``None`` and is
                not a subclass of :class:`PowerKeywordsImplementation`.
        """
        if implementation_class is None:
            PowerKeywords.implementation_class = PowerKeywordsImplementation
            return

        if not (isinstance(implementation_class, type) and issubclass(implementation_class, PowerKeywordsImplementation)):
            raise TypeError("implementation_class must be a subclass of PowerKeywordsImplementation")

        PowerKeywords.implementation_class = implementation_class

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection passed to the
                underlying implementation.
        """
        self.ssh_connection = ssh_connection
        self.implementation = PowerKeywords.implementation_class(ssh_connection)

    def get_implementation(self) -> PowerKeywordsImplementation:
        """Return the implementation instance backing this keyword object.

        Returns:
            PowerKeywordsImplementation: The implementation instance
            constructed for this :class:`PowerKeywords`.
        """
        return self.implementation

    def power_on(self, host_name: str) -> bool:
        """Power on the given host and wait for it to be in a good state.

        Args:
            host_name (str): The name of the host.

        Returns:
            bool: True if the host powers on successfully.

        Raises:
            KeywordException: If the host fails to power on within the
                expected time.
        """
        return self.implementation.power_on(host_name)

    def is_powered_on(self, host_name: str, power_on_wait_timeout: int = 1800) -> bool:
        """Check that the host is powered on and in a good state.

        Args:
            host_name (str): The name of the host.
            power_on_wait_timeout (int): The time to wait for the host to
                be powered on, in seconds.

        Returns:
            bool: True if the host is powered on, healthy and has no
            failure alarms; False otherwise.
        """
        return self.implementation.is_powered_on(host_name, power_on_wait_timeout)

    def power_on_from_localhost(self, host_name: str, ignore_error: bool = False) -> int:
        """Power on the host by running ``ipmitool`` locally against its BMC.

        Runs the IPMI command on the machine executing the automation
        (localhost) rather than over the SSH connection. Required for
        simplex labs, where the only controller's SSH session dies when
        it is powered off.

        Args:
            host_name (str): The name of the host whose BMC to target.
            ignore_error (bool): When False (default), a non-zero ipmitool
                return code raises a KeywordException. When True, it is
                logged and returned without raising.

        Returns:
            int: The ipmitool process return code (0 on success).
        """
        return self.implementation.power_on_from_localhost(host_name, ignore_error=ignore_error)

    def power_off_from_localhost(self, host_name: str, ignore_error: bool = False) -> int:
        """Power off the host by running ``ipmitool`` locally against its BMC.

        Runs the IPMI command on the machine executing the automation
        (localhost) rather than over the SSH connection. Required for
        simplex labs, where the only controller's SSH session dies when
        it is powered off.

        Args:
            host_name (str): The name of the host whose BMC to target.
            ignore_error (bool): When False (default), a non-zero ipmitool
                return code raises a KeywordException. When True, it is
                logged and returned without raising.

        Returns:
            int: The ipmitool process return code (0 on success).
        """
        return self.implementation.power_off_from_localhost(host_name, ignore_error=ignore_error)

    def is_chassis_power_off_from_localhost(self, host_name: str) -> bool:
        """Check that the host's chassis power is off by running ``ipmitool`` locally against its BMC.

        Runs the IPMI command on the machine executing the automation
        (localhost) rather than over the SSH connection, so it works while
        the node is powered off. It is a single check, not a wait: poll it
        (for example with ``validate_equals_with_retry``) to wait for power off.

        Args:
            host_name (str): The name of the host whose BMC to target.

        Returns:
            bool: True only if the BMC reports the chassis power is off. False
            if it reports on, or if the status could not be read.
        """
        return self.implementation.is_chassis_power_off_from_localhost(host_name)

    def is_chassis_power_on_from_localhost(self, host_name: str) -> bool:
        """Check that the host's chassis power is on by running ``ipmitool`` locally against its BMC.

        Runs the IPMI command on the machine executing the automation
        (localhost) rather than over the SSH connection. It is a single check,
        not a wait, and only reflects the BMC chassis state, not that the node
        has booted: poll it (for example with ``validate_equals_with_retry``)
        and use the host availability checks for the boot.

        Args:
            host_name (str): The name of the host whose BMC to target.

        Returns:
            bool: True only if the BMC reports the chassis power is on. False
            if it reports off, or if the status could not be read.
        """
        return self.implementation.is_chassis_power_on_from_localhost(host_name)

    def power_off(self, host_name: str) -> bool:
        """Power off the host.

        Args:
            host_name (str): The name of the host.

        Returns:
            bool: True if the host is powered off successfully.

        Raises:
            KeywordException: If the host fails to power off within the
                expected time.
        """
        return self.implementation.power_off(host_name)

    def is_powered_off(self, host_name: str) -> bool:
        """Wait for the host to be powered off.

        Args:
            host_name (str): The name of the host.

        Returns:
            bool: True if the host is powered off and host operations
            are disabled; False otherwise.
        """
        return self.implementation.is_powered_off(host_name)

    def is_subcloud_powered_off(self, subcloud_name: str) -> bool:
        """Wait for all controllers of a subcloud to be powered off.

        Args:
            subcloud_name (str): The name of the subcloud to check.

        Returns:
            bool: True if every controller of the subcloud is powered off; False otherwise.
        """
        return self.implementation.is_subcloud_powered_off(subcloud_name)

    def power_cycle(self, host_name: str) -> None:
        """Power cycle the host.

        Args:
            host_name (str): The name of the host.
        """
        self.implementation.power_cycle(host_name)

    def power_off_subcloud(self, subcloud_name: str) -> None:
        """Power off all controllers of a subcloud via BMC.

        Args:
            subcloud_name (str): The name of the subcloud whose controllers are powered off.
        """
        self.implementation.power_off_subcloud(subcloud_name)

    def set_subcloud_boot_device_pxe(self, subcloud_name: str, host_name: str) -> bool:
        """Set the next boot device of a subcloud host to PXE (network boot).

        Args:
            subcloud_name (str): The name of the subcloud.
            host_name (str): The name of the host in the subcloud.

        Returns:
            bool: True if the boot device was successfully set to PXE.
        """
        return self.implementation.set_subcloud_boot_device_pxe(subcloud_name, host_name)

    def power_on_subcloud_host(self, subcloud_name: str, host_name: str) -> None:
        """Send an IPMI chassis power on to a subcloud host without waiting for it to be healthy.

        Args:
            subcloud_name (str): The name of the subcloud.
            host_name (str): The name of the host in the subcloud.
        """
        self.implementation.power_on_subcloud_host(subcloud_name, host_name)

    def set_boot_device_pxe(self, host_name: str) -> bool:
        """Set the next boot device of the host to PXE (network boot).

        Args:
            host_name (str): The name of the host.

        Returns:
            bool: True if the boot device was successfully set to PXE.
        """
        return self.implementation.set_boot_device_pxe(host_name)
