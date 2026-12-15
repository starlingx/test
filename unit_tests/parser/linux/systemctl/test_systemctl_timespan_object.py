"""Unit tests for SystemCTLTimespanObject."""

from framework.exceptions.keyword_exception import KeywordException
from keywords.linux.systemctl.object.systemctl_timespan_object import SystemCTLTimespanObject


def test_timespan_seconds():
    """Tests a time span in seconds, as printed for the barbican units."""
    assert SystemCTLTimespanObject("15s").get_total_seconds() == 15


def test_timespan_minutes_and_seconds():
    """Tests the default start timeout of a unit without a timeout setting."""
    assert SystemCTLTimespanObject("1min 30s").get_total_seconds() == 90


def test_timespan_small_and_large_units():
    """Tests milliseconds and hours."""
    assert SystemCTLTimespanObject("500ms").get_total_seconds() == 0.5
    assert SystemCTLTimespanObject("1h 2min 3s").get_total_seconds() == 3723


def test_timespan_infinity():
    """Tests that 'infinity' is an infinite number of seconds."""
    assert SystemCTLTimespanObject("infinity").get_total_seconds() == float("inf")


def test_timespan_keeps_the_text():
    """Tests the text representation."""
    assert str(SystemCTLTimespanObject(" 1min 30s ")) == "1min 30s"


def test_timespan_invalid_text_raises():
    """Tests that text that is not a time span raises."""
    for invalid_text in ["", "fifteen seconds", "15 s", "15x"]:
        try:
            SystemCTLTimespanObject(invalid_text)
            assert False, f"Should raise for '{invalid_text}'"
        except KeywordException as exception:
            assert "Unexpected systemd time span" in str(exception)
