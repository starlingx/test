from typing import List, Optional


class PtpMetricsExporterSnapshotObject:
    """State of the ptp-metrics-exporter application before a test changed it.

    A test restores only the difference between this snapshot and the state it
    created, so it never removes what was installed before it started.
    """

    def __init__(self, app_status: Optional[str], app_version: Optional[str], labelled_host_names: List[str], user_overrides: Optional[dict], ptp_instance_names: List[str]):
        """Initialize the snapshot.

        Args:
            app_status (Optional[str]): Status of the application row, or None if the application is absent.
            app_version (Optional[str]): Version of the application row, or None if the application is absent.
            labelled_host_names (List[str]): PTP hosts that already carry the exporter label.
            user_overrides (Optional[dict]): Parsed user helm overrides of the chart (empty when none), or None if the application is absent.
            ptp_instance_names (List[str]): Names of the PTP instances present, sorted.
        """
        self.app_status = app_status
        self.app_version = app_version
        self.labelled_host_names = labelled_host_names
        self.user_overrides = user_overrides
        self.ptp_instance_names = ptp_instance_names

    def get_app_status(self) -> Optional[str]:
        """Get the application status at snapshot time.

        Returns:
            Optional[str]: Status of the application row, or None if absent.
        """
        return self.app_status

    def get_app_version(self) -> Optional[str]:
        """Get the application version at snapshot time.

        Returns:
            Optional[str]: Version of the application row, or None if absent.
        """
        return self.app_version

    def get_labelled_host_names(self) -> List[str]:
        """Get the hosts that were already labelled.

        Returns:
            List[str]: PTP hosts carrying the exporter label at snapshot time.
        """
        return self.labelled_host_names

    def get_user_overrides(self) -> Optional[dict]:
        """Get the user helm overrides of the chart.

        Returns:
            Optional[dict]: Parsed user overrides (empty when none), or None if the application was absent.
        """
        return self.user_overrides

    def get_ptp_instance_names(self) -> List[str]:
        """Get the PTP instances present at snapshot time.

        Returns:
            List[str]: Names of the PTP instances, sorted.
        """
        return self.ptp_instance_names

    def __str__(self) -> str:
        """Get a readable representation.

        Returns:
            str: The recorded state.
        """
        return f"PtpMetricsExporterSnapshotObject(app_status={self.app_status}, app_version={self.app_version}, labelled_hosts={self.labelled_host_names}, user_overrides={self.user_overrides!r}, ptp_instances={self.ptp_instance_names})"
