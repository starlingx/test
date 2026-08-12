"""Output parser for Prometheus-format metrics."""

import re
import math
from typing import Dict, List, Optional


class PrometheusMetricsOutput:
    """Parses raw Prometheus metrics text into queryable data.

    Accepts a list of metric lines from a /metrics endpoint scrape
    and provides methods to extract values by name, prefix, or label.
    """

    def __init__(self, lines: List[str]) -> None:
        """Initialize with raw metric lines.

        Args:
            lines (List[str]): Raw lines from Prometheus /metrics endpoint.
        """
        self._lines = lines

    def get_lines(self) -> List[str]:
        """Get all raw metric lines.

        Returns:
            List[str]: All lines from the scrape output.
        """
        return self._lines

    def get_metric_finiteness(self) -> Dict[str, bool]:
        """Classify each metric using all its samples, including timestamped ones.

        Returns:
            Dict[str, bool]: Whether every observed sample of each metric is finite.
        """
        result = {}
        pattern = r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?:[^"{}]|"(?:\\.|[^"\\])*")*\})?\s+(\S+)(?:\s+\S+)?$'
        for line in self._lines:
            match = re.fullmatch(pattern, line.strip())
            if match is None:
                continue
            name, sample = match.groups()
            try:
                finite = math.isfinite(float(sample))
            except ValueError:
                continue
            result[name] = result.get(name, True) and finite
        return result

    def get_metric_sum(self, metric_name: str) -> Optional[float]:
        """Sum all values for a given metric name across label combinations.

        Args:
            metric_name (str): Full metric name.

        Returns:
            Optional[float]: Sum of all matching values, or None if not found.
        """
        total = 0.0
        found = False
        for line in self._lines:
            if self._is_data_line(line) and line.startswith(metric_name):
                value = self._parse_value(line)
                if value is not None:
                    total += value
                    found = True
        return total if found else None

    def get_metrics_by_prefix(self, prefix: str) -> Dict[str, float]:
        """Get all metrics matching a prefix as a dictionary.

        Args:
            prefix (str): Metric name prefix.

        Returns:
            Dict[str, float]: Dictionary of full metric line key to value.
        """
        metrics = {}
        for line in self._lines:
            if self._is_data_line(line) and line.startswith(prefix):
                parts = line.split()
                if len(parts) >= 2:
                    value = self._parse_value(line)
                    if value is not None:
                        metrics[parts[0]] = value
        return metrics

    def count_metrics_with_prefix(self, prefix: str) -> int:
        """Count how many metric data lines match a prefix.

        Args:
            prefix (str): Metric name prefix.

        Returns:
            int: Number of matching metric lines (excludes comments).
        """
        count = 0
        for line in self._lines:
            if self._is_data_line(line) and line.startswith(prefix):
                count += 1
        return count

    def get_label_values_for_prefix(self, metric_prefix: str, label_name: str) -> List[str]:
        """Get the distinct values of a label across all metrics matching a prefix.

        Scans every data line whose metric name starts with metric_prefix and
        collects the distinct values of the given label.

        Args:
            metric_prefix (str): Metric name prefix to match.
            label_name (str): Label key whose values to collect.

        Returns:
            List[str]: Sorted list of distinct label values.
        """
        values = set()
        for line in self._lines:
            if not self._is_data_line(line) or not line.startswith(metric_prefix):
                continue
            label_value = self._extract_label_value(line, label_name)
            if label_value is not None:
                values.add(label_value)
        return sorted(values)

    def get_metric_value_with_label(
        self, metric_name: str, label_name: str, label_value: str
    ) -> Optional[float]:
        """Get a metric value filtered by a specific label.

        Args:
            metric_name (str): Metric name prefix.
            label_name (str): Label key to filter by.
            label_value (str): Expected label value.

        Returns:
            Optional[float]: Value of the first matching metric, or None.
        """
        label_pattern = f'{label_name}="{label_value}"'
        for line in self._lines:
            if (
                self._is_data_line(line)
                and line.startswith(metric_name)
                and label_pattern in line
            ):
                value = self._parse_value(line)
                if value is not None:
                    return value
        return None

    def has_metric_with_label(
        self, metric_name: str, label_name: str, label_value: str
    ) -> bool:
        """Check if a metric exists with a specific label value.

        Args:
            metric_name (str): Metric name prefix.
            label_name (str): Label key to check.
            label_value (str): Expected label value.

        Returns:
            bool: True if at least one matching metric exists.
        """
        return (
            self.get_metric_value_with_label(metric_name, label_name, label_value)
            is not None
        )

    def get_declared_type_families(self) -> List[str]:
        """Get the metric family names declared on ``# TYPE`` lines.

        A family can be declared with zero samples, so this answers "does the
        exporter declare the family" independently of its data lines.

        Returns:
            List[str]: Family names in the order their ``# TYPE <name> <type>`` lines appear.
        """
        families = []
        for line in self._lines:
            if line.startswith("# TYPE "):
                parts = line.split()
                if len(parts) >= 3:
                    families.append(parts[2])
        return families

    def get_label_sets_for_metric(self, metric_name: str) -> List[Dict[str, str]]:
        """Get the label set of every sample of a metric family.

        The name is matched against the sample name, which must be equal to it, so
        ``ptp_offset`` does not match ``ptp_offset_from_master_ns``. A counter family
        is declared without ``_total`` but its samples carry it, so pass the sample
        name (``<family>_total``) to read a counter.

        Args:
            metric_name (str): Exact sample name.

        Returns:
            List[Dict[str, str]]: One label dictionary per sample line; an empty
            dictionary for a sample without a label block.
        """
        label_sets = []
        for line in self._lines:
            if self._is_data_line(line) and re.split(r"[{\s]", line.strip(), maxsplit=1)[0] == metric_name:
                label_sets.append(self._parse_sample_labels(line))
        return label_sets

    def get_help_line_count(self) -> int:
        """Count the ``# HELP`` lines.

        Returns:
            int: Number of ``# HELP`` lines.
        """
        return sum(1 for line in self._lines if line.startswith("# HELP"))

    def get_type_line_count(self) -> int:
        """Count the ``# TYPE`` lines.

        Returns:
            int: Number of ``# TYPE`` lines.
        """
        return sum(1 for line in self._lines if line.startswith("# TYPE"))

    def ends_with_eof_marker(self) -> bool:
        """Check if the last non-empty line is the OpenMetrics ``# EOF`` terminator.

        Returns:
            bool: True if the document ends with ``# EOF``.
        """
        non_empty_lines = [line.strip() for line in self._lines if line.strip()]
        return bool(non_empty_lines) and non_empty_lines[-1] == "# EOF"

    def _parse_sample_labels(self, line: str) -> Dict[str, str]:
        """Parse the label block of a sample line into a dictionary.

        Args:
            line (str): A Prometheus sample line (e.g. 'name{key="value"} 1').

        Returns:
            Dict[str, str]: Label key to value; empty when the line has no label block.
        """
        match = re.search(r"\{(.*)\}", line)
        if not match:
            return {}
        return dict(re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"', match.group(1)))

    def _is_data_line(self, line: str) -> bool:
        """Check if a line is a data line (not a comment or empty).

        Args:
            line (str): Metric line.

        Returns:
            bool: True if the line contains metric data.
        """
        return bool(line) and not line.startswith("#")

    def _extract_label_value(self, line: str, label_name: str) -> Optional[str]:
        """Extract the value of a label from a single metric line.

        Args:
            line (str): A Prometheus metric line (e.g. 'metric{name="x",id="0"} 42').
            label_name (str): The label key to read.

        Returns:
            Optional[str]: The label value, or None if the label is absent from the line.
        """
        match = re.search(rf'(?:\{{|,)\s*{re.escape(label_name)}="([^"]*)"',line)
        return match.group(1) if match else None

    def _parse_value(self, line: str) -> Optional[float]:
        """Parse the numeric value from a metric line.

        Args:
            line (str): A Prometheus metric line (e.g. 'metric_name{labels} 42').

        Returns:
            Optional[float]: Parsed value, or None if parsing fails.
        """
        parts = line.split()
        if len(parts) >= 2:
            try:
                return float(parts[-1])
            except ValueError:
                return None
        return None

    def __str__(self) -> str:
        """Human-readable representation.

        Returns:
            str: Summary of metrics output.
        """
        return f"PrometheusMetricsOutput(lines={len(self._lines)})"
