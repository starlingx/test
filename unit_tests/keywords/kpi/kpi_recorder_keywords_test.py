"""Unit tests for batched KPI recording."""

from unittest.mock import NonCallableMagicMock, patch

from framework.database.objects.kpi import Kpi
from framework.database.objects.kpi_measure import KpiMeasure
from framework.database.operations.kpi_operation import KpiOperation
from keywords.kpi import kpi_recorder_keywords as module


def make_measures() -> list:
    """Build three measurements over two KPIs.

    Returns:
        list: KPI measurements.
    """
    cpu = Kpi(product="PRODUCT", kpi_category="Category", kpi_name="cpu", kpi_node_role="controller-0", kpi_detail="avg", kpi_group="group_a")
    mem = Kpi(product="PRODUCT", kpi_category="Category", kpi_name="mem", kpi_node_role="controller-0", kpi_detail="avg", kpi_group="group_a")
    return [KpiMeasure(kpi=cpu, kpi_value=1.0, kpi_measure_details={"phase": "a"}), KpiMeasure(kpi=mem, kpi_value=2.0), KpiMeasure(kpi=cpu, kpi_value=3.0, kpi_measure_details={"phase": "b"})]


def make_recorder(session_id: str = "session-1") -> tuple:
    """Build a recorder with a mocked client and run context.

    Args:
        session_id (str): Session id returned by the run context.

    Returns:
        tuple: The recorder and its mocked client.
    """
    patch.object(module, "get_logger").start()
    patch("keywords.base_keyword.get_logger").start()
    patch.object(module, "ConfigurationManager").start().get_database_config.return_value.use_database.return_value = True
    context = patch.object(module, "RunContextManager").start()
    context.get_session_id.return_value = session_id
    context.get_test_case_result_id.return_value = 42
    client = NonCallableMagicMock()  # BaseKeyword wraps callable attributes; the real client is not callable
    with patch.object(module, "KpiApiClient", return_value=client):
        recorder = module.KpiRecorderKeywords()
    return recorder, client


def teardown_function():
    """Stop the patches started by a test."""
    patch.stopall()


def test_record_kpi_measures_resolves_kpis_once_and_inserts_all_measures_once():
    """
    Tests that recording makes one KPI resolution call and one measurement insert call.
    """
    recorder, client = make_recorder()
    measures = make_measures()
    client.get_or_create_kpis.return_value = {KpiOperation.get_kpi_key(measures[0].get_kpi()): 11, KpiOperation.get_kpi_key(measures[1].get_kpi()): 12}

    recorder.record_kpi_measures(measures)

    client.get_or_create_kpis.assert_called_once()
    assert len(client.get_or_create_kpis.call_args.args[0]) == 3
    client.insert_kpi_measures.assert_called_once()
    rows = client.insert_kpi_measures.call_args.args[0]
    assert [(row["kpi_id"], row["kpi_value"]) for row in rows] == [(11, 1.0), (12, 2.0), (11, 3.0)]
    assert {row["session_id"] for row in rows} == {"session-1"}
    assert {row["test_case_result_id"] for row in rows} == {42}
    assert rows[0]["kpi_measure_details"] == {"phase": "a"}
    client.get_or_create_kpi.assert_not_called()
    client.insert_kpi_measure.assert_not_called()


def test_record_kpi_measures_skips_without_session():
    """
    Tests that nothing is sent when the run has no session id.
    """
    recorder, client = make_recorder(session_id=None)

    recorder.record_kpi_measures(make_measures())

    client.get_or_create_kpis.assert_not_called()
    client.insert_kpi_measures.assert_not_called()


def test_record_kpi_measures_does_not_insert_when_resolution_fails():
    """
    Tests that a failed KPI resolution is logged and no measurements are inserted.
    """
    recorder, client = make_recorder()
    client.get_or_create_kpis.side_effect = ValueError("Unable to look up KPIs.")

    recorder.record_kpi_measures(make_measures())

    client.insert_kpi_measures.assert_not_called()
