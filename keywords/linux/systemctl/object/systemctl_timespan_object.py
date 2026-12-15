import re

from framework.exceptions.keyword_exception import KeywordException


class SystemCTLTimespanObject:
    """Represents a systemd time span as printed by 'systemctl show', for example '15s' or '1min 30s'.

    The value 'infinity' is kept as an infinite number of seconds.
    """

    INFINITY = "infinity"
    SECONDS_PER_UNIT = {
        "us": 0.000001,
        "ms": 0.001,
        "s": 1,
        "min": 60,
        "h": 3600,
        "d": 86400,
        "w": 604800,
        "month": 2629800,
        "y": 31557600,
    }
    TOKEN_PATTERN = re.compile(r"(\d+(?:\.\d+)?)(us|ms|s|min|h|d|w|month|y)")

    def __init__(self, timespan_text: str):
        """Constructor.

        Args:
            timespan_text (str): Time span as printed by systemd (for example '1min 30s' or 'infinity').

        Raises:
            KeywordException: If the text is not a systemd time span.
        """
        self.timespan_text = timespan_text.strip()
        self.total_seconds = self._parse_total_seconds()

    def _parse_total_seconds(self) -> float:
        """Convert the text into seconds.

        Returns:
            float: Number of seconds, infinite for 'infinity'.

        Raises:
            KeywordException: If the text is not a systemd time span.
        """
        if self.timespan_text == self.INFINITY:
            return float("inf")
        tokens = self.timespan_text.split()
        matches = [self.TOKEN_PATTERN.fullmatch(token) for token in tokens]
        if not tokens or None in matches:
            raise KeywordException(f"Unexpected systemd time span: '{self.timespan_text}'")
        return sum(float(match.group(1)) * self.SECONDS_PER_UNIT[match.group(2)] for match in matches)

    def get_total_seconds(self) -> float:
        """Get the time span in seconds.

        Returns:
            float: Number of seconds, infinite for 'infinity'.
        """
        return self.total_seconds

    def __str__(self) -> str:
        """Human readable representation.

        Returns:
            str: The time span as printed by systemd.
        """
        return self.timespan_text
