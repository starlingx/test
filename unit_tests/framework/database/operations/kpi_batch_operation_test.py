"""Unit tests for the batched KPI catalog lookup and KPI measurement insert."""

import json
from unittest.mock import MagicMock

import pytest

from framework.database.objects.kpi import Kpi
from framework.database.operations.kpi_measure_operation import KpiMeasureOperation
from framework.database.operations.kpi_operation import KpiOperation


def make_kpi(name: str, detail: str = "avg", group: str = "group_a") -> Kpi:
    """Build a KPI for the tests.

    Args:
        name (str): KPI name.
        detail (str): KPI detail.
        group (str): KPI group.

    Returns:
        Kpi: The KPI.
    """
    return Kpi(product="PRODUCT", kpi_category="Category", kpi_name=name, kpi_node_role="controller-0", kpi_detail=detail, kpi_group=group, kpi_unit="%", kpi_owner_team="team", kpi_description=f"{name} description")


def make_operation(cls: type, responses: list) -> object:
    """Build a database operation whose execute_values returns the given responses in order.

    Args:
        cls (type): Operation class.
        responses (list): Values returned by successive execute_values calls.

    Returns:
        object: The operation with a mocked database manager.
    """
    operation = cls.__new__(cls)
    operation.database_operation_manager = MagicMock()
    operation.database_operation_manager.execute_values.side_effect = responses
    return operation


def test_get_or_create_kpis_uses_one_select_when_all_exist():
    """
    Tests that existing KPIs are resolved with a single SELECT and nothing is inserted.
    """
    cpu, mem = make_kpi("cpu"), make_kpi("mem")
    operation = make_operation(KpiOperation, [[(11, *KpiOperation.get_kpi_key(cpu)), (12, *KpiOperation.get_kpi_key(mem))]])

    kpi_ids = operation.get_or_create_kpis([cpu, mem, make_kpi("cpu")])

    assert kpi_ids == {KpiOperation.get_kpi_key(cpu): 11, KpiOperation.get_kpi_key(mem): 12}
    calls = operation.database_operation_manager.execute_values.call_args_list
    assert len(calls) == 1
    assert calls[0].args[0].startswith("SELECT kpi_id")
    assert len(calls[0].args[1]) == 2


def test_get_or_create_kpis_inserts_only_missing_kpis_in_one_statement():
    """
    Tests that missing KPIs are created with a single multi-row INSERT.
    """
    cpu, mem, disk = make_kpi("cpu"), make_kpi("mem"), make_kpi("disk")
    operation = make_operation(KpiOperation, [[(11, *KpiOperation.get_kpi_key(cpu))], [(21, *KpiOperation.get_kpi_key(mem)), (22, *KpiOperation.get_kpi_key(disk))]])

    kpi_ids = operation.get_or_create_kpis([cpu, mem, disk])

    assert kpi_ids == {KpiOperation.get_kpi_key(cpu): 11, KpiOperation.get_kpi_key(mem): 21, KpiOperation.get_kpi_key(disk): 22}
    insert = operation.database_operation_manager.execute_values.call_args_list[1]
    assert insert.args[0].startswith("INSERT INTO kpi ")
    assert [row[2] for row in insert.args[1]] == ["mem", "disk"]
    assert insert.args[1][0][5:] == ("group_a", "%", "team", "mem description")


def test_get_or_create_kpis_uses_lowest_id_for_duplicate_catalog_rows():
    """
    Tests that the lowest kpi_id wins when the catalog holds duplicates for a key.
    """
    cpu = make_kpi("cpu")
    operation = make_operation(KpiOperation, [[(30, *KpiOperation.get_kpi_key(cpu)), (7, *KpiOperation.get_kpi_key(cpu))]])

    assert operation.get_or_create_kpis([cpu]) == {KpiOperation.get_kpi_key(cpu): 7}


def test_get_or_create_kpis_keeps_statistics_apart():
    """
    Tests that the same KPI name with a different detail is a different KPI.
    """
    average, maximum = make_kpi("cpu", "avg"), make_kpi("cpu", "max")
    operation = make_operation(KpiOperation, [[], [(1, *KpiOperation.get_kpi_key(average)), (2, *KpiOperation.get_kpi_key(maximum))]])

    kpi_ids = operation.get_or_create_kpis([average, maximum])

    assert kpi_ids[KpiOperation.get_kpi_key(average)] == 1
    assert kpi_ids[KpiOperation.get_kpi_key(maximum)] == 2


def test_get_or_create_kpis_fails_when_lookup_or_insert_fails():
    """
    Tests that a failed lookup or a short insert result raises instead of losing KPIs.
    """
    with pytest.raises(ValueError, match="Unable to look up KPIs"):
        make_operation(KpiOperation, [None]).get_or_create_kpis([make_kpi("cpu")])
    with pytest.raises(ValueError, match="Unable to create KPIs"):
        make_operation(KpiOperation, [[], []]).get_or_create_kpis([make_kpi("cpu")])


def test_get_or_create_kpis_with_no_kpis_does_not_query():
    """
    Tests that an empty list makes no database call.
    """
    operation = make_operation(KpiOperation, [])

    assert operation.get_or_create_kpis([]) == {}
    operation.database_operation_manager.execute_values.assert_not_called()


def test_create_kpi_measures_inserts_all_rows_in_one_statement():
    """
    Tests that measurements are inserted with one multi-row INSERT and their ids returned in order.
    """
    operation = make_operation(KpiMeasureOperation, [[(101,), (102,)]])
    measures = [
        {"kpi_id": 1, "session_id": "session", "kpi_value": 1.5, "kpi_measure_details": {"phase": "a"}, "collected_at": "2026-01-01T00:00:00+00:00"},
        {"kpi_id": 2, "session_id": "session", "kpi_value": 2.5, "test_case_result_id": 9, "notes": "note"},
    ]

    assert operation.create_kpi_measures(measures) == [101, 102]
    call = operation.database_operation_manager.execute_values.call_args
    assert call.args[0].startswith("INSERT INTO kpi_measure")
    assert "%s::jsonb" in call.kwargs["template"]
    assert call.kwargs["fetch"] is True
    first, second = call.args[1]
    assert first[:5] == (1, "session", None, 1.5, json.dumps({"phase": "a"}))
    assert first[6] == "2026-01-01T00:00:00+00:00"
    assert second[2] == 9 and second[4] == "{}" and second[7] == "note"
    assert second[6] is not None


def test_create_kpi_measures_fails_when_rows_are_missing():
    """
    Tests that an insert returning fewer ids than rows raises.
    """
    operation = make_operation(KpiMeasureOperation, [[(101,)]])

    with pytest.raises(ValueError, match="Unable to insert kpi_measure rows"):
        operation.create_kpi_measures([{"kpi_id": 1, "session_id": "s", "kpi_value": 1.0}, {"kpi_id": 2, "session_id": "s", "kpi_value": 2.0}])


def test_create_kpi_measures_with_no_rows_does_not_query():
    """
    Tests that an empty list makes no database call.
    """
    operation = make_operation(KpiMeasureOperation, [])

    assert operation.create_kpi_measures([]) == []
    operation.database_operation_manager.execute_values.assert_not_called()
