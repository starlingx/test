import datetime
import re
from typing import Any, Optional, Union

from tabulate import tabulate

from framework.database.objects.kpi import Kpi
from framework.database.objects.kpi_measure import KpiMeasure
from keywords.kpi.object.dor_recovery_host_object import DorRecoveryHostObject

# Per-host DOR record, logged by report_dor_recovery when that host finishes recovering:
#   "report_dor_recovery : Info : controller-1 is DEGRADED ; DOR Recovery  9:55 mins ( 595 secs) ..."
# The seconds are the active controller's uptime at that moment. The mtcAgent startup header
# ("daemon_service_run : Info : controller-0  is ACTIVE  ; DOR Recovery ... (dor timeout in 1200 secs)")
# marks the start of DOR tracking, not a host recovery, so it is not matched.
DOR_RECORD_PATTERN = r"report_dor_recovery\s*:\s*Info\s*:\s*(\S+)\s+is\s+(ACTIVE|ENABLED|FAILED|DEGRADED)\s+;\s+DOR\s+Recovery.*?\(\s*(\d+)\s+secs\)"
# Host name in either mtcAgent "available" line format (group 1 or group 2):
#   "Info : compute-0 fdff:10:82:3::564a unlocked-enabled-available (<uuid>)"  (management IP optional)
#   "mtcInvApi_update_state : Info : controller-1 available (seq:14)"
# AIO subfunction lines ("controller-0-worker unlocked-enabled-available") capture "controller-0-worker",
# which is not a tracked host, so they are ignored.
AVAILABLE_RECORD_PATTERN = r"Info\s*:\s*(\S+)\s+(?:\S+\s+)?unlocked-enabled-available|mtcInvApi_update_state\s*:\s*Info\s*:\s*(\S+)\s+available\b"
TIMESTAMP_PATTERN = r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3})"
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%f"
KPI_PREFIX = "dead-office-recovery"
POWER_OFF_TO_AVAILABLE_PREFIX = "power-off-to-available"
KPI_PRODUCT = "WRCP"
KPI_CATEGORY = "MTC"
KPI_GROUP = "dead_office_recovery"
KPI_UNIT = "s"
KPI_NOTES = "Measured from /var/log/mtcAgent.log after all hosts were powered off and on"


class DorRecoveryOutput:
    """Dead Office Recovery results of every host, parsed from mtcAgent.log lines.

    Only lines logged at or after the power-off time are used. For each host the first report_dor_recovery
    record gives the recovery time, the last "available" line gives the availability time, and every
    report_dor_recovery record contributes to the list of states.
    """

    def __init__(
        self,
        dor_lines: Union[str, list[str]],
        available_lines: Union[str, list[str]],
        host_names: list[str],
        power_off_time: datetime.datetime,
    ):
        """Constructor.

        Args:
            dor_lines (Union[str, list[str]]): mtcAgent.log lines containing "DOR Recovery".
            available_lines (Union[str, list[str]]): mtcAgent.log lines that mark a host available.
            host_names (list[str]): Names of the hosts to build results for.
            power_off_time (datetime.datetime): Power-off time on the controller clock.
        """
        self.power_off_time = power_off_time
        self.hosts = [DorRecoveryHostObject(host_name, power_off_time) for host_name in host_names]
        self._parse_dor_records(self._to_lines(dor_lines))
        self._parse_available_records(self._to_lines(available_lines))

    def _to_lines(self, raw_output: Union[str, list[str]]) -> list[str]:
        """Normalize raw command output to a list of lines.

        Args:
            raw_output (Union[str, list[str]]): Output of the grep command.

        Returns:
            list[str]: Lines of the output.
        """
        if isinstance(raw_output, str):
            return raw_output.splitlines()
        return list(raw_output)

    def _get_timestamp(self, line: str) -> Optional[datetime.datetime]:
        """Get the timestamp of a log line.

        Args:
            line (str): mtcAgent.log line.

        Returns:
            Optional[datetime.datetime]: The timestamp, or None if the line has none.
        """
        match = re.search(TIMESTAMP_PATTERN, line)
        if match is None:
            return None
        return datetime.datetime.strptime(match.group(1), TIMESTAMP_FORMAT)

    def _find_host(self, host_name: str) -> Optional[DorRecoveryHostObject]:
        """Find a host result by name without raising.

        Args:
            host_name (str): Name of the host.

        Returns:
            Optional[DorRecoveryHostObject]: The host result, or None if the host is not tracked.
        """
        for host in self.hosts:
            if host.get_host_name() == host_name:
                return host
        return None

    def _parse_dor_records(self, lines: list[str]) -> None:
        """Apply the per-host report_dor_recovery records logged at or after the power-off to the host results.

        Args:
            lines (list[str]): mtcAgent.log lines containing "DOR Recovery". Only report_dor_recovery lines are used.
        """
        records = []
        for line in lines:
            timestamp = self._get_timestamp(line)
            match = re.search(DOR_RECORD_PATTERN, line)
            if timestamp is None or match is None or timestamp < self.power_off_time:
                continue
            records.append((timestamp, match.group(1), match.group(2), int(match.group(3))))

        # Oldest first, so the first record of a host is the one that sets its recovery time.
        records.sort(key=lambda record: record[0])
        for _, host_name, dor_status, recovery_seconds in records:
            host = self._find_host(host_name)
            if host is None:
                continue
            if not host.has_dor_record():
                host.set_recovery_seconds(recovery_seconds)
            host.add_dor_status(dor_status)

    def _parse_available_records(self, lines: list[str]) -> None:
        """Apply the last "available" line at or after the power-off to each host.

        The last line is used because a host can be marked available, then degraded, then available again
        once the degrade clears (seen on AIO controllers after DOR). The caller reads the log right after the
        hosts are confirmed available and before any lock/unlock, so later transitions are not included.

        Args:
            lines (list[str]): mtcAgent.log lines matching AVAILABLE_RECORD_PATTERN.
        """
        records = []
        for line in lines:
            timestamp = self._get_timestamp(line)
            match = re.search(AVAILABLE_RECORD_PATTERN, line)
            if timestamp is None or match is None or timestamp < self.power_off_time:
                continue
            records.append((timestamp, match.group(1) or match.group(2)))

        records.sort(key=lambda record: record[0])
        for timestamp, host_name in records:
            host = self._find_host(host_name)
            if host is not None:
                host.set_available_time(timestamp)

    def get_hosts(self) -> list[DorRecoveryHostObject]:
        """Get the results of all hosts.

        Returns:
            list[DorRecoveryHostObject]: Host results in the order the host names were given.
        """
        return self.hosts

    def get_host(self, host_name: str) -> DorRecoveryHostObject:
        """Get the result of one host.

        Args:
            host_name (str): Name of the host.

        Returns:
            DorRecoveryHostObject: The host result.

        Raises:
            ValueError: If the host is not tracked.
        """
        host = self._find_host(host_name)
        if host is None:
            raise ValueError(f"No DOR recovery result for host '{host_name}'")
        return host

    def get_host_names_missing_dor_record(self) -> list[str]:
        """Get the hosts with no DOR record after the power-off.

        Returns:
            list[str]: Host names.
        """
        return [host.get_host_name() for host in self.hosts if not host.has_dor_record()]

    def get_host_names_missing_available_record(self) -> list[str]:
        """Get the hosts with no "available" line after the power-off.

        Returns:
            list[str]: Host names.
        """
        return [host.get_host_name() for host in self.hosts if not host.has_available_record()]

    def get_host_names_with_failed_record(self) -> list[str]:
        """Get the hosts that reported FAILED in a DOR record (double reboot).

        Returns:
            list[str]: Host names.
        """
        return [host.get_host_name() for host in self.hosts if host.has_failed_record()]

    def _get_recovery_seconds_of(self, host_names: list[str]) -> list[int]:
        """Get the recovery time of each named host.

        Args:
            host_names (list[str]): Names of the hosts.

        Returns:
            list[int]: Recovery seconds, in the order of the names.

        Raises:
            ValueError: If a host has no DOR record or no host is given.
        """
        if not host_names:
            raise ValueError("At least one host name is required")
        recovery_seconds = []
        for host_name in host_names:
            seconds = self.get_host(host_name).get_recovery_seconds()
            if seconds is None:
                raise ValueError(f"Host '{host_name}' has no DOR record")
            recovery_seconds.append(seconds)
        return recovery_seconds

    def get_average_recovery_seconds(self, host_names: list[str]) -> float:
        """Get the average DOR recovery time of the named hosts.

        Args:
            host_names (list[str]): Names of the hosts.

        Returns:
            float: Average seconds.

        Raises:
            ValueError: If a host has no DOR record or no host is given.
        """
        recovery_seconds = self._get_recovery_seconds_of(host_names)
        return sum(recovery_seconds) / len(recovery_seconds)

    def get_max_recovery_seconds(self, host_names: list[str]) -> float:
        """Get the longest DOR recovery time of the named hosts.

        Args:
            host_names (list[str]): Names of the hosts.

        Returns:
            float: Maximum seconds.

        Raises:
            ValueError: If a host has no DOR record or no host is given.
        """
        return float(max(self._get_recovery_seconds_of(host_names)))

    def _get_kpi_columns(self, controller_names: list[str], worker_names: list[str], storage_names: list[str]) -> dict[str, float]:
        """Build the KPI columns in the order they are logged.

        Args:
            controller_names (list[str]): Names of the controllers.
            worker_names (list[str]): Names of the workers. Empty if the lab has none.
            storage_names (list[str]): Names of the storage hosts. Empty if the lab has none.

        Returns:
            dict[str, float]: KPI name to seconds. The six dead-office-recovery columns that apply to the
            topology come first, then one power-off-to-available column per host.

        Raises:
            ValueError: If a host has no DOR record or no "available" line.
        """
        columns = {}
        for controller_name in controller_names:
            columns[f"{KPI_PREFIX}-{controller_name.replace('-', '')}"] = float(self._get_recovery_seconds_of([controller_name])[0])
        if worker_names:
            columns[f"{KPI_PREFIX}-compute-avg"] = self.get_average_recovery_seconds(worker_names)
            columns[f"{KPI_PREFIX}-compute-max"] = self.get_max_recovery_seconds(worker_names)
        if storage_names:
            columns[f"{KPI_PREFIX}-storage-avg"] = self.get_average_recovery_seconds(storage_names)
            columns[f"{KPI_PREFIX}-storage-max"] = self.get_max_recovery_seconds(storage_names)
        for host in self.hosts:
            seconds = host.get_power_off_to_available_seconds()
            if seconds is None:
                raise ValueError(f"Host '{host.get_host_name()}' has no available line in mtcAgent.log")
            columns[f"{POWER_OFF_TO_AVAILABLE_PREFIX}-{host.get_host_name()}"] = seconds
        return columns

    def get_kpi_measures(self, controller_names: list[str], worker_names: list[str], storage_names: list[str], kpi_measure_details: dict[str, Any]) -> list[KpiMeasure]:
        """Get the KPIs as KpiMeasure objects, for KpiRecorderKeywords.

        Same values as get_kpi_values(): the DOR recovery time of each controller, the average and maximum
        of the workers and of the storage hosts (only when the lab has them), and the power-off to available
        time of each host.

        Args:
            controller_names (list[str]): Names of the controllers.
            worker_names (list[str]): Names of the workers. Empty if the lab has none.
            storage_names (list[str]): Names of the storage hosts. Empty if the lab has none.
            kpi_measure_details (dict[str, Any]): Details stored with every measure (e.g. lab_name, software_version).

        Returns:
            list[KpiMeasure]: One measure per KPI.

        Raises:
            ValueError: If a host has no DOR record or no "available" line.
        """
        measures = []
        for controller_name in controller_names:
            measures.append(self._create_kpi_measure(KPI_PREFIX, controller_name, "duration", float(self._get_recovery_seconds_of([controller_name])[0]), kpi_measure_details))
        if worker_names:
            measures.append(self._create_kpi_measure(KPI_PREFIX, "compute", "avg", self.get_average_recovery_seconds(worker_names), kpi_measure_details))
            measures.append(self._create_kpi_measure(KPI_PREFIX, "compute", "max", self.get_max_recovery_seconds(worker_names), kpi_measure_details))
        if storage_names:
            measures.append(self._create_kpi_measure(KPI_PREFIX, "storage", "avg", self.get_average_recovery_seconds(storage_names), kpi_measure_details))
            measures.append(self._create_kpi_measure(KPI_PREFIX, "storage", "max", self.get_max_recovery_seconds(storage_names), kpi_measure_details))
        for host in self.hosts:
            seconds = host.get_power_off_to_available_seconds()
            if seconds is None:
                raise ValueError(f"Host '{host.get_host_name()}' has no available line in mtcAgent.log")
            measures.append(self._create_kpi_measure(POWER_OFF_TO_AVAILABLE_PREFIX, host.get_host_name(), "duration", seconds, kpi_measure_details))
        return measures

    def _create_kpi_measure(self, kpi_name: str, node_role: str, detail: str, seconds: float, kpi_measure_details: dict[str, Any]) -> KpiMeasure:
        """Create one dead office recovery KpiMeasure.

        Args:
            kpi_name (str): KPI name (dead-office-recovery or power-off-to-available).
            node_role (str): Host name, or compute/storage for an average or maximum.
            detail (str): duration, avg or max.
            seconds (float): Measured time in seconds.
            kpi_measure_details (dict[str, Any]): Details stored with the measure.

        Returns:
            KpiMeasure: The measure.
        """
        kpi = Kpi(
            product=KPI_PRODUCT,
            kpi_category=KPI_CATEGORY,
            kpi_name=kpi_name,
            kpi_node_role=node_role,
            kpi_detail=detail,
            kpi_group=KPI_GROUP,
            kpi_unit=KPI_UNIT,
            kpi_description=f"{kpi_name} {detail} of {node_role}",
        )
        return KpiMeasure(kpi=kpi, kpi_value=seconds, kpi_measure_details=dict(kpi_measure_details), notes=KPI_NOTES)

    def get_kpi_headers(self, controller_names: list[str], worker_names: list[str], storage_names: list[str]) -> list[str]:
        """Get the KPI column names for the lab topology.

        Args:
            controller_names (list[str]): Names of the controllers.
            worker_names (list[str]): Names of the workers. Empty if the lab has none.
            storage_names (list[str]): Names of the storage hosts. Empty if the lab has none.

        Returns:
            list[str]: Column names, aligned with get_kpi_values().

        Raises:
            ValueError: If a host has no DOR record or no "available" line.
        """
        return list(self._get_kpi_columns(controller_names, worker_names, storage_names).keys())

    def get_kpi_values(self, controller_names: list[str], worker_names: list[str], storage_names: list[str]) -> list[float]:
        """Get the KPI values for the lab topology.

        Args:
            controller_names (list[str]): Names of the controllers.
            worker_names (list[str]): Names of the workers. Empty if the lab has none.
            storage_names (list[str]): Names of the storage hosts. Empty if the lab has none.

        Returns:
            list[float]: Seconds, aligned with get_kpi_headers().

        Raises:
            ValueError: If a host has no DOR record or no "available" line.
        """
        return list(self._get_kpi_columns(controller_names, worker_names, storage_names).values())

    def _format_minutes_seconds(self, seconds: Optional[float]) -> str:
        """Format seconds as MM:SS.

        Args:
            seconds (Optional[float]): Seconds, or None if unknown.

        Returns:
            str: "MM:SS", or "n/a" if the value is unknown.
        """
        if seconds is None:
            return "n/a"
        total_seconds = int(round(seconds))
        return f"{total_seconds // 60:02d}:{total_seconds % 60:02d}"

    def get_summary_table(self, host_availability: dict[str, str]) -> str:
        """Build the per-host recovery summary table.

        Args:
            host_availability (dict[str, str]): Current availability of each host (from system host-list).

        Returns:
            str: Table with the availability of each host and the time from power-off to available (MM:SS).
        """
        rows = []
        for host in self.hosts:
            notes = []
            if not host.has_dor_record():
                notes.append("no DOR record")
            if host.has_failed_record():
                notes.append("FAILED (double reboot)")
            if not host.has_available_record():
                notes.append("no available line")
            rows.append(
                [
                    host.get_host_name(),
                    host_availability.get(host.get_host_name(), "unknown"),
                    self._format_minutes_seconds(host.get_power_off_to_available_seconds()),
                    ", ".join(notes),
                ]
            )
        return tabulate(rows, headers=["Host", "Availability", "Power-off to available (MM:SS)", "Notes"], tablefmt="grid")

    def __str__(self) -> str:
        """Get a readable description of the results.

        Returns:
            str: Number of hosts and the power-off time.
        """
        return f"DorRecoveryOutput(hosts={len(self.hosts)}, power_off_time={self.power_off_time})"
