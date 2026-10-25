import re

from keywords.k8s.raw_metrics.object.kubectl_raw_metric_object import KubectlRawMetricObject


class KubectlGetRawMetricsOutput:
    """
    Class to parse the output from the `kubectl get --raw /metrics` command.

    This class processes the raw metrics output, extracting metric names, labels, and values,
    and stores them in instances of `KubectlRawMetricObject`.
    """

    def __init__(self, kubectl_get_raw_metrics_output: str):
        """
        Initializes the object by parsing the output from the `kubectl get --raw /metrics` command.

        Parses each line of the provided output, extracting metric names, labels, and values, and stores them as
        instances of `KubectlRawMetricObject` in the `kubectl_raw_metrics` list. Lines that are empty or start with
        a '#' character are ignored.
        the regex pattern matches lines in the format:
        metric_name{label1="value1", label2="value2"} value
        example: "apiserver_requested_deprecated_apis{group="helm.toolkit.fluxcd.io"} 1

        Args:
            kubectl_get_raw_metrics_output (str): The raw string output from the kubectl metrics command.

        """
        pattern = re.compile(r"^(?P<metric>\w+)\{(?P<labels>[^}]*)\}\s+(?P<value>.+)$")
        self.kubectl_raw_metrics: [KubectlRawMetricObject] = []
        for line in kubectl_get_raw_metrics_output:
            if not line or line.startswith("#"):
                continue
            match = pattern.match(line)
            if match:
                raw_metric = KubectlRawMetricObject()
                metric = match.group("metric")
                raw_metric.set_metric(metric)
                labels = dict(item.split("=") for item in match.group("labels").split(",") if "=" in item)
                labels = {k: v.strip('"') for k, v in labels.items()}
                raw_metric.set_labels(labels)

                value = match.group("value")
                raw_metric.set_value(value)

                self.kubectl_raw_metrics.append(raw_metric)

    def get_raw_metrics(self) -> list[KubectlRawMetricObject]:
        """
        Return parsed raw metrics objects.

        Returns:
            list[KubectlRawMetricObject]: List of parsed raw metrics objects.
        """
        return self.kubectl_raw_metrics

    def get_metrics_matching_labels(self, labels: dict[str, str] | None = None) -> list[KubectlRawMetricObject]:
        """
        Return the parsed raw metrics whose labels have all of the given values.

        Args:
            labels (dict[str, str] | None): the label names and the values they must have, for example
                {"verb": "LIST", "resource": "pods"}. When None or empty, every metric is returned.

        Returns:
            list[KubectlRawMetricObject]: the metrics whose labels contain every given name with the given value.
        """
        if not labels:
            return self.kubectl_raw_metrics
        return [metric for metric in self.kubectl_raw_metrics if all(metric.get_labels().get(name) == value for name, value in labels.items())]

    def get_total_value(self, labels: dict[str, str] | None = None) -> float:
        """
        Return the sum of the values of the raw metrics whose labels have all of the given values.

        Args:
            labels (dict[str, str] | None): the label names and the values they must have. When None or empty,
                the values of every metric are summed.

        Returns:
            float: the sum of the values of the matching metrics, 0.0 when no metric matches.
        """
        return sum(float(metric.get_value()) for metric in self.get_metrics_matching_labels(labels))
