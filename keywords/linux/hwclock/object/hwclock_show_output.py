"""Parser for the output of 'hwclock --show'."""

import re
from datetime import datetime
from typing import Union

from framework.exceptions.keyword_exception import KeywordException

# util-linux prints the hardware clock as ISO 8601 with fractional seconds and the UTC offset,
# for example "2026-11-25 16:23:59.546413-05:00".
HWCLOCK_TIME_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d+)?[+-]\d{2}:?\d{2}")


class HwClockShowOutput:
    """Parses the hardware clock time out of 'hwclock --show' output."""

    def __init__(self, hwclock_output: Union[str, list]):
        """Parse the hardware clock time from the raw output.

        Args:
            hwclock_output (Union[str, list]): Raw output of 'hwclock --show'.

        Raises:
            KeywordException: If the output contains no ISO 8601 time with a UTC offset.
        """
        output = "\n".join(hwclock_output) if isinstance(hwclock_output, list) else hwclock_output
        match = HWCLOCK_TIME_PATTERN.search(output)
        if not match:
            raise KeywordException(f"No hardware clock time found in the hwclock output: {output.strip()}")
        self.hardware_time = datetime.fromisoformat(match.group(0))

    def get_hardware_time(self) -> datetime:
        """Get the parsed hardware clock time.

        Returns:
            datetime: The hardware clock time, with its UTC offset.
        """
        return self.hardware_time

    def get_epoch_time(self) -> int:
        """Get the hardware clock time as seconds since the epoch.

        Returns:
            int: The hardware clock time in epoch seconds.
        """
        return int(self.hardware_time.timestamp())
