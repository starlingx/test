"""Unit tests for selecting and summing the metrics of the 'kubectl get --raw /metrics' output."""

from keywords.k8s.raw_metrics.object.kubectl_get_raw_metrics_output import KubectlGetRawMetricsOutput

METRICS = [
    "# HELP apiserver_request_total Counter of apiserver requests.\n",
    "# TYPE apiserver_request_total counter\n",
    'apiserver_request_total{code="200",resource="pods",scope="namespace",subresource="",verb="LIST"} 7\n',
    'apiserver_request_total{code="200",resource="pods",scope="namespace",subresource="",verb="LIST"} 5\n',
    'apiserver_request_total{code="200",resource="pods",scope="cluster",subresource="",verb="LIST"} 100\n',
    'apiserver_request_total{code="200",resource="nodes",scope="resource",subresource="status",verb="GET"} 3.5\n',
    "\n",
]


def test_every_metric_is_returned_without_labels():
    """Without labels every parsed metric is returned, and comment and empty lines are skipped."""
    output = KubectlGetRawMetricsOutput(METRICS)
    assert len(output.get_metrics_matching_labels()) == 4
    assert len(output.get_metrics_matching_labels({})) == 4


def test_metrics_are_selected_by_all_given_labels():
    """A metric matches only when every given label has the given value, and an empty label value is matched."""
    output = KubectlGetRawMetricsOutput(METRICS)
    selected = output.get_metrics_matching_labels({"verb": "LIST", "resource": "pods", "scope": "namespace", "subresource": ""})
    assert [metric.get_value() for metric in selected] == ["7", "5"]


def test_total_value_sums_only_the_matching_metrics():
    """The total is the sum of the values of the matching metrics, as a float."""
    output = KubectlGetRawMetricsOutput(METRICS)
    assert output.get_total_value({"verb": "LIST", "resource": "pods", "scope": "namespace"}) == 12.0
    assert output.get_total_value() == 115.5


def test_total_value_is_zero_when_no_metric_matches():
    """A label that no metric has gives a total of zero instead of an error."""
    assert KubectlGetRawMetricsOutput(METRICS).get_total_value({"verb": "DELETE"}) == 0.0
