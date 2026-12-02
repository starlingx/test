"""
KPI API Client — Orchestrates KPI data insertion into the database.

Provides easy-to-use functions for recording KPI measurements by
coordinating the underlying database operations.
"""

from typing import Any, Dict, List, Optional, Tuple

from framework.database.objects.kpi import Kpi
from framework.database.operations.kpi_measure_operation import KpiMeasureOperation
from framework.database.operations.kpi_operation import KpiOperation
from framework.database.operations.lab_runtime_config_operation import LabRuntimeConfigOperation
from framework.database.operations.run_operation import RunOperation
from framework.database.operations.standalone_session_operation import StandaloneSessionOperation
from framework.logging.automation_logger import get_logger


class KpiApiClient:
    """
    Client for inserting KPI data into the database.

    Orchestrates the operations needed to record KPI measurements.
    """

    def __init__(self):
        """
        Initialize the KPI API client.
        """
        self._kpi_operation = KpiOperation()
        self._lab_runtime_config_operation = LabRuntimeConfigOperation()
        self._run_operation = RunOperation()
        self._session_operation = StandaloneSessionOperation()
        self._measure_operation = KpiMeasureOperation()

    def get_or_create_kpi(
        self,
        product: str,
        kpi_category: str,
        kpi_name: str,
        kpi_node_role: str,
        kpi_detail: str,
        kpi_group: str,
        kpi_unit: Optional[str] = None,
        kpi_owner_team: Optional[str] = None,
        kpi_description: Optional[str] = None,
    ) -> int:
        """
        Get an existing KPI by its unique attributes, or create it if it doesn't exist.

        Args:
            product: Product name (e.g. 'WRCP').
            kpi_category: Category (e.g. 'MTC', 'DC').
            kpi_name: KPI name (e.g. 'cyclictest_latency').
            kpi_node_role: Node role (e.g. 'controller-0').
            kpi_detail: Detail/stat (e.g. 'avg', 'max', 'p99_9999').
            kpi_group: Group (e.g. 'cyclictest', 'swact').
            kpi_unit: Unit of measurement (e.g. 'ns', 's', '%').
            kpi_owner_team: Owning team name.
            kpi_description: Description of the KPI.

        Returns:
            int: The kpi_id.
        """
        get_logger().log_info(f"Getting or creating KPI '{kpi_name}' ({kpi_detail})")
        kpi_id = self._kpi_operation.get_or_create_kpi(
            product=product,
            kpi_category=kpi_category,
            kpi_name=kpi_name,
            kpi_node_role=kpi_node_role,
            kpi_detail=kpi_detail,
            kpi_group=kpi_group,
            kpi_unit=kpi_unit,
            kpi_owner_team=kpi_owner_team,
            kpi_description=kpi_description,
        )
        get_logger().log_info(f"KPI resolved to kpi_id: {kpi_id}")
        return kpi_id

    def create_lab_runtime_config(
        self,
        kernel_type: Optional[str] = None,
        cstate_setting: Optional[str] = None,
        pstate_setting: Optional[str] = None,
        per_core_config: Optional[bool] = None,
        hyperthreading_enabled: Optional[bool] = None,
        cpu_platform_cores: Optional[int] = None,
        cpu_application_cores: Optional[int] = None,
        cpu_application_isolated_cores: Optional[int] = None,
        hugepages_2m: Optional[int] = None,
        hugepages_1g: Optional[int] = None,
        network_latency_ms: Optional[float] = None,
        bandwidth_mbps: Optional[float] = None,
        host_labels: Optional[Dict[str, Any]] = None,
        installed_apps: Optional[Dict[str, Any]] = None,
        extra_config: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Register a lab runtime configuration.

        Args:
            kernel_type: 'STD' or 'RT'.
            cstate_setting: e.g. 'Disabled', 'C1', 'C1E'.
            pstate_setting: e.g. 'P0', 'Enabled (P0)'.
            per_core_config: Per-core configuration active.
            hyperthreading_enabled: Hyperthreading state.
            cpu_platform_cores: Number of platform cores.
            cpu_application_cores: Number of application cores.
            cpu_application_isolated_cores: Number of isolated cores.
            hugepages_2m: 2MB hugepages count.
            hugepages_1g: 1GB hugepages count.
            network_latency_ms: Network latency in ms.
            bandwidth_mbps: Bandwidth in Mbps.
            host_labels: Per-host labels dict.
            installed_apps: Installed apps dict.
            extra_config: Additional configuration data.

        Returns:
            int: The lab_runtime_config_id.
        """
        get_logger().log_info("Creating lab_runtime_config")
        config_id = self._lab_runtime_config_operation.create_lab_runtime_config(
            kernel_type=kernel_type,
            cstate_setting=cstate_setting,
            pstate_setting=pstate_setting,
            per_core_config=per_core_config,
            hyperthreading_enabled=hyperthreading_enabled,
            cpu_platform_cores=cpu_platform_cores,
            cpu_application_cores=cpu_application_cores,
            cpu_application_isolated_cores=cpu_application_isolated_cores,
            hugepages_2m=hugepages_2m,
            hugepages_1g=hugepages_1g,
            network_latency_ms=network_latency_ms,
            bandwidth_mbps=bandwidth_mbps,
            host_labels=host_labels,
            installed_apps=installed_apps,
            extra_config=extra_config,
        )
        get_logger().log_info(f"Created lab_runtime_config_id: {config_id}")
        return config_id

    def create_standalone_run(
        self,
        run_name: str,
        product: str,
        run_type_id: int,
        build_info_id: int,
        platform_build_info_id: int,
    ) -> int:
        """
        Create a standalone run (without requiring a test plan).

        Args:
            run_name: Descriptive name for the run.
            product: Product name (e.g. 'WRCP').
            run_type_id: Run type ID.
            build_info_id: Build info ID for the software build.
            platform_build_info_id: Platform build info ID.

        Returns:
            int: The run_id.
        """
        get_logger().log_info(f"Creating standalone run '{run_name}'")
        run_id = self._run_operation.create_standalone_run(run_name, product, run_type_id, build_info_id, platform_build_info_id)
        get_logger().log_info(f"Created run_id: {run_id}")
        return run_id

    def create_standalone_session(
        self,
        run_id: int,
        lab_id: int,
        tag: str,
        lab_runtime_config_id: int,
        session_info_id: int = -1,
        sys_type: Optional[str] = None,
    ) -> str:
        """
        Create a standalone test session.

        Args:
            run_id: Run ID from create_standalone_run.
            lab_id: execution_target_id of the lab.
            tag: Descriptive tag for the session.
            session_info_id: Maps to a TestPlan's session_info_id (defaults to -1).
            sys_type: System type (e.g. 'AIO-DX', 'Standard').
            lab_runtime_config_id: ID from create_lab_runtime_config.

        Returns:
            str: The session_id (UUID string).
        """
        get_logger().log_info(f"Creating standalone session (tag='{tag}')")
        session_id = self._session_operation.create_standalone_session(
            run_id,
            lab_id,
            tag,
            lab_runtime_config_id=lab_runtime_config_id,
            session_info_id=session_info_id,
            sys_type=sys_type,
        )
        get_logger().log_info(f"Created session_id: {session_id}")
        return session_id

    def insert_kpi_measure(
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
        Insert a single KPI measurement.

        Args:
            kpi_id: KPI ID from the kpi catalog table.
            session_id: Session UUID from create_standalone_session.
            kpi_value: The measured value.
            test_case_result_id: Specific test execution UUID (for drill-down).
            kpi_baseline_id: Baseline to compare against.
            kpi_measure_details: Additional metadata dict.
            collected_at: ISO 8601 timestamp. Defaults to now.
            notes: Free-form notes.
            kpi_subcloud_version: Subcloud software version the measurement was
                taken against. Defaults to None (null).

        Returns:
            int: The kpi_measure_id.
        """
        get_logger().log_info(f"Inserting kpi_measure (kpi_id={kpi_id}, value={kpi_value})")
        measure_id = self._measure_operation.create_kpi_measure(
            kpi_id,
            session_id,
            kpi_value,
            test_case_result_id=test_case_result_id,
            kpi_baseline_id=kpi_baseline_id,
            kpi_measure_details=kpi_measure_details,
            collected_at=collected_at,
            notes=notes,
            kpi_subcloud_version=kpi_subcloud_version,
        )
        get_logger().log_info(f"Created kpi_measure_id: {measure_id}")
        return measure_id

    def get_or_create_kpis(self, kpis: List[Kpi]) -> Dict[Tuple[str, str, str, str, str], int]:
        """Get the ids of many KPIs, creating the missing ones in one batch.

        Args:
            kpis (List[Kpi]): The KPIs; duplicates are allowed.

        Returns:
            Dict[Tuple[str, str, str, str, str], int]: kpi_id for each KPI key, see KpiOperation.get_kpi_key.
        """
        get_logger().log_info(f"Resolving {len(kpis)} KPIs in one batch")
        kpi_ids = self._kpi_operation.get_or_create_kpis(kpis)
        get_logger().log_info(f"Resolved {len(kpi_ids)} distinct KPIs")
        return kpi_ids

    def insert_kpi_measures(self, measures: List[Dict[str, Any]]) -> List[int]:
        """Insert many KPI measurements in one multi-row INSERT.

        Args:
            measures (List[Dict[str, Any]]): Measurements, see KpiMeasureOperation.create_kpi_measures.

        Returns:
            List[int]: The kpi_measure_ids, in input order.
        """
        get_logger().log_info(f"Inserting {len(measures)} kpi_measure rows in one batch")
        measure_ids = self._measure_operation.create_kpi_measures(measures)
        get_logger().log_info(f"Created {len(measure_ids)} kpi_measure rows")
        return measure_ids
