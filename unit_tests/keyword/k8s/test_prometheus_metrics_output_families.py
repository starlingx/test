"""Unit tests for the OpenMetrics family and label accessors of PrometheusMetricsOutput."""

import pytest

from keywords.k8s.telemetry.object.prometheus_metrics_output import PrometheusMetricsOutput

OPENMETRICS_DOCUMENT = [
    "# HELP ptp_sync_state 1 if synchronized, 0 otherwise",
    "# TYPE ptp_sync_state gauge",
    'ptp_sync_state{instance="ptp1",domain="24",node="controller-0"} NaN',
    'ptp_sync_state{instance="ptp2",domain="24",node="controller-0"} 1.0',
    "# HELP ptp_offset_from_master_ns PTP slave clock offset to master in nanoseconds",
    "# TYPE ptp_offset_from_master_ns gauge",
    'ptp_offset_from_master_ns{instance="ptp1",domain="24",node="controller-0"} NaN',
    "# HELP ptp_sync_messages_received Total Sync messages received",
    "# TYPE ptp_sync_messages_received counter",
    'ptp_sync_messages_received_total{instance="ptp1",iface="ens1f0",domain="24",node="controller-0"} 0.0',
    "# HELP ptp_port_state IEEE 1588 port state enumeration",
    "# TYPE ptp_port_state gauge",
    "# EOF",
]


def test_declared_type_families_follow_the_type_lines() -> None:
    """Every ``# TYPE`` line yields its family name, in document order, including a family without samples."""
    output = PrometheusMetricsOutput(OPENMETRICS_DOCUMENT)
    assert output.get_declared_type_families() == ["ptp_sync_state", "ptp_offset_from_master_ns", "ptp_sync_messages_received", "ptp_port_state"]


def test_label_sets_hold_one_dictionary_per_sample() -> None:
    """Each sample of the family gives its own label set, so a sample of another instance is not hidden."""
    output = PrometheusMetricsOutput(OPENMETRICS_DOCUMENT)
    assert output.get_label_sets_for_metric("ptp_sync_state") == [
        {"instance": "ptp1", "domain": "24", "node": "controller-0"},
        {"instance": "ptp2", "domain": "24", "node": "controller-0"},
    ]


def test_label_sets_match_the_full_family_name_only() -> None:
    """A prefix of a family name does not match, and neither does the ``_total`` sample name of a counter family."""
    output = PrometheusMetricsOutput(OPENMETRICS_DOCUMENT)
    assert output.get_label_sets_for_metric("ptp_sync") == []
    assert output.get_label_sets_for_metric("ptp_offset_from_master") == []
    assert output.get_label_sets_for_metric("ptp_sync_messages_received") == []
    assert len(output.get_label_sets_for_metric("ptp_sync_messages_received_total")) == 1


def test_label_values_may_contain_commas_braces_equals_and_escaped_quotes() -> None:
    """Label values are read between their quotes, so separators and escaped quotes inside a value survive."""
    output = PrometheusMetricsOutput([r'family{instance="a,b",path="x=1}",note="say \"hi\"",node=""} 1.0'])
    assert output.get_label_sets_for_metric("family") == [{"instance": "a,b", "path": "x=1}", "note": r"say \"hi\"", "node": ""}]


def test_help_and_type_line_counts() -> None:
    """HELP and TYPE lines are counted separately from samples."""
    output = PrometheusMetricsOutput(OPENMETRICS_DOCUMENT)
    assert output.get_help_line_count() == 4
    assert output.get_type_line_count() == 4


@pytest.mark.parametrize("lines, expected", [(OPENMETRICS_DOCUMENT, True), (["family 1"], False), (["# EOF", "family 1"], False)])
def test_ends_with_eof_marker(lines: list, expected: bool) -> None:
    """The document ends with ``# EOF`` only when the last non-empty line is that terminator."""
    assert PrometheusMetricsOutput(lines).ends_with_eof_marker() is expected
