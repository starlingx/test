"""
KPI Recorder Keywords — Framework-level recording of KPI measurements.

Accepts KpiMeasure objects and persists them to the kpi and kpi_measure
tables, handling session resolution and the underlying KPI catalog and
measurement inserts. Tests build KpiMeasure objects and delegate all
persistence concerns to this class.
"""

from typing import List

from config.configuration_manager import ConfigurationManager
from framework.database.objects.kpi_measure import KpiMeasure
from framework.database.operations.kpi_operation import KpiOperation
from framework.logging.automation_logger import get_logger
from framework.runner.objects.run_context_manager import RunContextManager
from keywords.base_keyword import BaseKeyword
from keywords.kpi.kpi_api_client import KpiApiClient


class KpiRecorderKeywords(BaseKeyword):
    """
    Keywords for recording KPI measurements into the new KPI tables.
    """

    def __init__(self):
        """
        Initialize the KPI recorder.
        """
        self._kpi_client = KpiApiClient()

    def record_kpi_measures(self, kpi_measures: List[KpiMeasure]) -> None:
        """
        Record a list of KPI measurements to the kpi and kpi_measure tables.

        Measurements are anchored to the session supplied by the run context.
        A run that was not given a session has nothing to attach the KPIs to,
        so the upload is skipped rather than creating a run mid-test-execution.

        Args:
            kpi_measures (List[KpiMeasure]): The measurements to record.
        """
        if not kpi_measures:
            get_logger().log_info("No KPI measures to record")
            return

        if not ConfigurationManager.get_database_config().use_database():
            get_logger().log_info("Database is disabled, skipping KPI recording")
            return

        session_id = RunContextManager.get_session_id()
        if not session_id:
            get_logger().log_info("This run has no session id, so the KPI measures were not recorded.")
            return

        test_case_result_id = RunContextManager.get_test_case_result_id()

        try:
            # Resolve every KPI in one lookup (plus one insert for new KPIs), then insert
            # all measurements in one statement instead of two round trips per KPI.
            kpi_ids = self._kpi_client.get_or_create_kpis([measure.get_kpi() for measure in kpi_measures])
            rows = [
                {
                    "kpi_id": kpi_ids[KpiOperation.get_kpi_key(measure.get_kpi())],
                    "session_id": session_id,
                    "kpi_value": measure.get_kpi_value(),
                    "test_case_result_id": test_case_result_id,
                    "kpi_measure_details": measure.get_kpi_measure_details(),
                    "collected_at": measure.get_collected_at(),
                    "notes": measure.get_notes(),
                    "kpi_subcloud_version": measure.get_kpi_subcloud_version(),
                }
                for measure in kpi_measures
            ]
            self._kpi_client.insert_kpi_measures(rows)

            get_logger().log_info(f"=== Recorded {len(kpi_measures)} KPI measurements ===")

        except Exception as e:
            get_logger().log_error(f"Failed to record KPI measures: {e}")
            get_logger().log_info("Continuing execution despite KPI recording failure")
