import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from framework.database.connection.database_operation_manager import DatabaseOperationManager


class KpiMeasureOperation:
    """
    Database operations for the kpi_measure table.
    """

    def __init__(self):
        self.database_operation_manager = DatabaseOperationManager()

    def create_kpi_measure(
        self,
        kpi_id: int,
        session_id: str,
        kpi_value: float,
        test_case_result_id: Optional[str] = None,
        kpi_baseline_id: Optional[int] = None,
        kpi_measure_details: Optional[Dict[str, Any]] = None,
        collected_at: Optional[str] = None,
        notes: Optional[str] = None,
        kpi_subcloud_version: Optional[str] = None,
    ) -> int:
        """
        Inserts a KPI measurement into the database.

        Args:
            kpi_id (int): KPI ID from the kpi catalog table.
            session_id (str): Session UUID.
            kpi_value (float): The measured value.
            test_case_result_id (Optional[str]): Specific test execution UUID (for drill-down).
            kpi_baseline_id (Optional[int]): Baseline to compare against.
            kpi_measure_details (Optional[Dict[str, Any]]): Additional metadata dict.
            collected_at (Optional[str]): ISO 8601 timestamp. Defaults to now.
            notes (Optional[str]): Free-form notes.
            kpi_subcloud_version (Optional[str]): Subcloud software version the measurement was
                taken against. Defaults to None (null).

        Returns:
            int: The kpi_measure_id.

        Raises:
            ValueError: If unable to insert the measurement.
        """
        if collected_at is None:
            collected_at = datetime.now(timezone.utc).isoformat()

        details_json = json.dumps(kpi_measure_details) if kpi_measure_details else "{}"

        # Values are query parameters, so quotes in details or notes are stored as is.
        insert_query = "INSERT INTO kpi_measure (kpi_id, session_id, test_case_result_id, kpi_value, kpi_measure_details, kpi_baseline_id, collected_at, is_displayed, notes, kpi_subcloud_version) VALUES (%s, %s, %s, %s, %s, %s, %s, true, %s, %s) RETURNING kpi_measure_id"

        results = self.database_operation_manager.execute_query(insert_query, params=(kpi_id, session_id, test_case_result_id, kpi_value, details_json, kpi_baseline_id, collected_at, notes, kpi_subcloud_version))

        if results:
            return results[0][0]

        raise ValueError("Unable to insert kpi_measure.")

    def create_kpi_measures(self, measures: List[Dict[str, Any]]) -> List[int]:
        """Inserts many KPI measurements in one multi-row INSERT.

        Args:
            measures (List[Dict[str, Any]]): One dict per measurement with the keys
                kpi_id, session_id, kpi_value and, optionally, test_case_result_id,
                kpi_baseline_id, kpi_measure_details, collected_at, notes and
                kpi_subcloud_version. collected_at defaults to now.

        Returns:
            List[int]: The kpi_measure_ids, in input order.

        Raises:
            ValueError: If the insert fails or does not return one id per measurement.
        """
        if not measures:
            return []
        now = datetime.now(timezone.utc).isoformat()
        rows = [
            (
                measure["kpi_id"],
                measure["session_id"],
                measure.get("test_case_result_id"),
                measure["kpi_value"],
                json.dumps(measure.get("kpi_measure_details") or {}),
                measure.get("kpi_baseline_id"),
                measure.get("collected_at") or now,
                measure.get("notes"),
                measure.get("kpi_subcloud_version"),
            )
            for measure in measures
        ]
        query = "INSERT INTO kpi_measure (kpi_id, session_id, test_case_result_id, kpi_value, kpi_measure_details, kpi_baseline_id, collected_at, is_displayed, notes, kpi_subcloud_version) VALUES %s RETURNING kpi_measure_id"
        results = self.database_operation_manager.execute_values(query, rows, template="(%s, %s, %s, %s, %s::jsonb, %s, %s, true, %s, %s)", fetch=True)
        if results is None or len(results) != len(rows):
            raise ValueError("Unable to insert kpi_measure rows.")
        return [row[0] for row in results]
