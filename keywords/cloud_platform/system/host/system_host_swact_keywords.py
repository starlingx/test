import time

from config.configuration_manager import ConfigurationManager
from config.lab.objects.lab_type_enum import LabTypeEnum
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals_with_retry
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.command_wrappers import source_openrc
from keywords.cloud_platform.system.host.objects.system_host_object import SystemHostObject
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.servicegroup.system_servicegroup_keywords import SystemServiceGroupKeywords


class SystemHostSwactKeywords(BaseKeyword):
    """
    System Host Swact Keywords
    """

    def __init__(self, ssh_connection: SSHConnection):
        """
        Constructor

        Args:
            ssh_connection (SSHConnection): SSH connection to use.
        """
        self.ssh_connection = ssh_connection

    def host_swact(self, swact_accepted_timeout: int = 300) -> bool:
        """
        Performs a controller switchover action (swact).

        Args:
            swact_accepted_timeout (int): timeout trying the swact

        Returns:
            bool: True if swact was successful, raises exception otherwise.
        """
        active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
        standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
        self.ssh_connection.send(source_openrc(f"system host-swact {active_controller.get_host_name()}"))

        # Checking whether the host can be swacted; if not, the process will retry until the timeout is reached.
        start = time.time()
        while time.time() - start < swact_accepted_timeout:
            if self.ssh_connection.get_return_code() == 1:
                get_logger().log_info("Fail to swact, trying again in 5 seconds")
                time.sleep(5)
                self.ssh_connection.send(source_openrc(f"system host-swact {active_controller.get_host_name()}"))
            else:
                get_logger().log_info(f"The swact of host {active_controller} to {standby_controller} was started")
                break
        else:
            raise KeywordException(f"Timeout: failed to swact host {active_controller}")

        self.validate_success_return_code(self.ssh_connection)
        is_swact_success = self.wait_for_swact(active_controller, standby_controller)
        if not is_swact_success:
            active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
            standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
            raise KeywordException(f"Swact was not successful. Current active controller is {active_controller} " f"and standby controller is {standby_controller}")
        return True

    def host_swact_with_error(self, host_name: str) -> str:
        """
        Runs a swact that is expected to be rejected.

        Args:
            host_name (str): host named in the 'system host-swact' command.

        Returns:
            str: the error message returned by the command.
        """
        output = self.ssh_connection.send(source_openrc(f"system host-swact {host_name}"))
        self.validate_cmd_rejection_return_code(self.ssh_connection)
        return "\n".join(output)

    def host_swact_force(self) -> bool:
        """
        Performs a controller force switchover action (swact).

        Returns:
            bool: True if swact --force was successful, raises exception otherwise.
        """
        active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
        standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
        self.ssh_connection.send(source_openrc(f"system host-swact --force {active_controller.get_host_name()}"))
        self.validate_success_return_code(self.ssh_connection)
        is_swact_success = self.wait_for_swact(active_controller, standby_controller)
        if not is_swact_success:
            active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
            standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
            raise KeywordException(f"Force swact was not successful. Current active controller is {active_controller} " f"and standby controller is {standby_controller}")
        return True

    def wait_for_swact(
        self,
        current_active_controller: SystemHostObject,
        current_standby_controller: SystemHostObject,
        swact_timeout: int = 1800,
    ) -> bool:
        """
        Waits for the swact action to complete by ensuring the controllers switch active -> standby and standby -> active.

        Args:
            current_active_controller (SystemHostObject): The current active controller.
            current_standby_controller (SystemHostObject): The current standby controller.
            swact_timeout (int): Timeout in seconds to wait for swact completion.

        Returns:
            bool: True if swact completed successfully, False otherwise.
        """
        timeout = time.time() + swact_timeout
        refresh_time = 5

        while time.time() < timeout:
            try:
                active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
                standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
                if active_controller.get_host_name() == current_standby_controller.get_host_name() and standby_controller.get_host_name() == current_active_controller.get_host_name():
                    return True
            except Exception:
                get_logger().log_info(f"Found an exception when running system host list command. " f"Trying again after {refresh_time} seconds")

            time.sleep(refresh_time)

        return False

    def ensure_controller_is_active(self, target_controller: str) -> None:
        """Ensure the given controller is the active controller, swacting if needed.

        No-op when the target controller is already active. Otherwise a swact is
        performed and the switchover is confirmed before returning. Works for any
        two-controller system reachable through this SSH connection - system
        controller, standalone system, or subcloud.

        Args:
            target_controller (str): Host name that must end up active (e.g. "controller-0").
        """
        active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
        standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
        if active_controller.get_host_name() == target_controller:
            get_logger().log_info(f"{target_controller} is already the active controller, no swact needed")
            return

        get_logger().log_info(f"Swacting to make {target_controller} the active controller")
        self.host_swact()
        self.wait_for_swact(active_controller, standby_controller)

    def ensure_duplex_subcloud_c0_is_active(self, subcloud_name: str) -> None:
        """
        Swact a Duplex subcloud in case controller-1 is the active one.

        Args:
            subcloud_name (str): The name of the subcloud to check.

        """
        lab_config = ConfigurationManager.get_lab_config()
        sc_config = lab_config.get_subcloud(subcloud_name)

        # Swact to controller-0 on subcloud if it is duplex
        if sc_config.get_lab_type() == LabTypeEnum.DUPLEX.value:
            subcloud_active_controller = SystemHostListKeywords(self.ssh_connection).get_active_controller()
            subcloud_standby_controller = SystemHostListKeywords(self.ssh_connection).get_standby_controller()
            if subcloud_active_controller.get_host_name() == "controller-1":
                self.host_swact()
                self.wait_for_swact(subcloud_active_controller, subcloud_standby_controller)

    def swact_if_active(self, host: str) -> bool:
        """
        Swact away from the host if it is the active controller, and wait for the swact to settle.

        A lock issued before the swact has fully completed races the role switch, so this waits
        rather than returning as soon as the swact is accepted.

        A single-controller system has no standby: get_standby_controller() raises there, the sole
        controller cannot be swacted, and the deploy state machine locks it directly. So when there
        is no standby the swact is skipped, which matches what the platform does on an all-in-one
        simplex system.

        Args:
            host(str): the hostname about to be locked.

        Returns:
            bool: True when a swact was performed, False when none was needed or possible.

        """
        host_list = SystemHostListKeywords(self.ssh_connection)
        if not host_list.is_active_controller(host):
            return False
        try:
            standby = host_list.get_standby_controller()
        except KeywordException:
            get_logger().log_info(f"{host} is the active controller but no standby exists; skipping swact")
            return False
        active = host_list.get_active_controller()
        self.host_swact()
        self.wait_for_swact(active, standby)
        self.wait_for_services_settled()
        if host_list.is_active_controller(host):
            raise KeywordException(f"{host} is still active after swact and service migration")
        return True

    def wait_for_services_settled(self, timeout: int = 300, poll_interval: int = 10) -> None:
        """Wait until every service group has settled (no go-active/go-standby) after a swact.

        wait_for_swact only confirms the controller ROLES have flipped in host-list; the Service
        Manager then keeps migrating the singleton service groups (horizon, etc.) off the old active
        for several more seconds. Locking the just-swacted-away controller in that window is rejected
        with 'Service <x> is only running on <host> ... please use "force lock" command' (rc=1),
        which fails an upgrade/rollback run even though the services drain moments later. This waits
        until no service group is in a transitional 'go-active'/'go-standby' state, i.e. the SM has
        finished the migration and a normal lock of the standby will be accepted.

        No-op-friendly: on a single controller there are no transitional groups so it returns at
        once. Generic: any swact-sensitive caller can use it.

        Args:
            timeout (int): seconds to wait for all service groups to leave transitional states.
            poll_interval (int): seconds between polls.
        """

        def services_settled() -> bool:
            groups = SystemServiceGroupKeywords(self.ssh_connection).get_system_servicegroup_list().system_servicegroup_list
            for group in groups:
                if group.get_state() in ("go-active-failed", "go-standby-failed"):
                    raise KeywordException(f"Service migration failed on {group.get_hostname()}: {group.get_state()}")
            transitional = [g for g in groups if g.get_state() in ("go-active", "go-standby")]
            if transitional:
                names = ", ".join(f"{g.service_group_name}@{g.get_hostname()}={g.get_state()}" for g in transitional)
                get_logger().log_info(f"[swact-settle] waiting for service groups to settle after swact: {names}")
                return False
            return True

        validate_equals_with_retry(
            services_settled,
            True,
            "all service groups settled (no go-active/go-standby) after swact",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )

    def wait_for_standby_available(self, timeout: int = 300, poll_interval: int = 15) -> None:
        """Wait until the standby controller is unlocked/enabled/available before a swact.

        A swact is rejected by the platform ("<standby> is not enabled and has operational state
        disabled. Standby controller must be operationally enabled.") whenever the standby
        controller has not finished coming up - most commonly right after it was deployed/rebooted
        during an upgrade or rollback. Issuing the swact in that window burns the swact retry budget
        and fails the run even though the standby settles seconds later. This waits for the standby
        to be administratively unlocked, operationally enabled, and available so the subsequent
        swact can actually succeed.

        No-op when there is no standby (single controller): get_standby_controller raises and this
        returns, matching the simplex path where no swact happens. Generic: any swact-sensitive
        caller can use it.

        Args:
            timeout (int): seconds to wait for the standby to become available.
            poll_interval (int): seconds between polls.
        """
        host_list = SystemHostListKeywords(self.ssh_connection)

        def standby_ready() -> bool:
            try:
                standby = host_list.get_standby_controller()
            except KeywordException:
                return True  # no standby to wait for (single controller)
            ready = (
                standby.get_administrative() == "unlocked"
                and standby.get_operational() == "enabled"
                and standby.get_availability() == "available"
            )
            if not ready:
                get_logger().log_info(
                    f"[swact-guard] waiting for standby {standby.get_host_name()} to be "
                    f"unlocked/enabled/available (admin={standby.get_administrative()} "
                    f"oper={standby.get_operational()} avail={standby.get_availability()})"
                )
            return ready

        validate_equals_with_retry(
            standby_ready,
            True,
            "standby controller is unlocked/enabled/available before swact",
            timeout=timeout,
            polling_sleep_time=poll_interval,
        )
