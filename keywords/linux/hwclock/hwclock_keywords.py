"""Keywords to set a host's system and hardware clock with date and hwclock."""

import shlex

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.linux.hwclock.object.hwclock_show_output import HwClockShowOutput

# Gives the command time to return and the clock to be read back before the host goes down.
REBOOT_DELAY_SECONDS = 30


class HwClockKeywords(BaseKeyword):
    """Keywords for 'date -s' and 'hwclock' on a host.

    Writing the system time into the hardware clock (RTC) makes a clock change survive
    a reboot, because the host loads its time from the RTC at boot. NTP should be
    disabled first, or it moves the clock back.

    The clock is always set to an absolute time, in a single sudo command, so a host whose
    user account expires at the new time is not refused by sudo halfway through.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the keywords with an SSH connection to the host.

        Args:
            ssh_connection (SSHConnection): Connection to the host whose clock to change.
        """
        self.ssh_connection = ssh_connection

    def get_hardware_clock_epochtime(self) -> int:
        """Get the host's hardware clock (RTC) time.

        Returns:
            int: The hardware clock time in epoch seconds.
        """
        output = self.ssh_connection.send_as_sudo("hwclock --show")
        self.validate_success_return_code(self.ssh_connection)
        hardware_clock = HwClockShowOutput(output)
        get_logger().log_info(f"Hardware clock is {hardware_clock.get_hardware_time()}")
        return hardware_clock.get_epoch_time()

    def set_clock_to_epochtime(self, epoch_time: int) -> None:
        """Set the host's system time and hardware clock to a given time, in one sudo command.

        Runs: date -s @<epoch_time> && hwclock --systohc

        Args:
            epoch_time (int): The time to set, in epoch seconds.
        """
        get_logger().log_info(f"Setting the system and hardware clock to epoch {epoch_time}")
        script = f"date -s @{epoch_time} && hwclock --systohc"
        self.ssh_connection.send_as_sudo(f"sh -c {shlex.quote(script)}")
        self.validate_success_return_code(self.ssh_connection)

    def set_clock_and_schedule_reboot(self, epoch_time: int, reboot_delay_seconds: int = REBOOT_DELAY_SECONDS) -> None:
        """Set the system and hardware clock to a given time and schedule a reboot, in one sudo command.

        For a host whose user account expires at the new time: once the clock has changed,
        sudo refuses that user ('account validation failure'), so the hardware clock sync and
        the reboot cannot be separate sudo commands. The reboot runs as a systemd timer after
        reboot_delay_seconds, so the command returns before the host goes down. The hardware
        clock cannot be read back afterwards without sudo; the command fails if
        'hwclock --systohc' fails.

        Args:
            epoch_time (int): The time to set, in epoch seconds.
            reboot_delay_seconds (int): Seconds between the clock change and the reboot. Defaults to REBOOT_DELAY_SECONDS.
        """
        get_logger().log_info(f"Setting the system and hardware clock to epoch {epoch_time} and rebooting in {reboot_delay_seconds} seconds")
        script = f"date -s @{epoch_time} && hwclock --systohc && systemd-run --on-active={reboot_delay_seconds} /bin/systemctl reboot"
        self.ssh_connection.send_as_sudo(f"sh -c {shlex.quote(script)}")
        self.validate_success_return_code(self.ssh_connection)
