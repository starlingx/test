"""Unit tests for the single-row KPI catalog lookup and KPI measurement insert."""

import json
from unittest.mock import MagicMock

from framework.database.operations.kpi_measure_operation import KpiMeasureOperation
from framework.database.operations.kpi_operation import KpiOperation

QUOTED = "value with 'quotes' and {'label': 'x'}"


def make_operation(cls: type, responses: list) -> object:
    """Build a database operation whose execute_query returns the given responses in order.

    Args:
        cls (type): Operation class.
        responses (list): Values returned by successive execute_query calls.

    Returns:
        object: The operation with a mocked database manager.
    """
    operation = cls.__new__(cls)
    operation.database_operation_manager = MagicMock()
    operation.database_operation_manager.execute_query.side_effect = responses
    return operation


def test_get_or_create_kpi_passes_values_as_parameters():
    """
    Tests that the lookup and the insert pass every value as a parameter, so quotes are not part of the SQL.
    """
    operation = make_operation(KpiOperation, [[], [(7,)]])

    kpi_id = operation.get_or_create_kpi("PRODUCT", "Category", QUOTED, "controller-0", "avg", "group", None, "team", QUOTED)

    assert kpi_id == 7
    select, insert = operation.database_operation_manager.execute_query.call_args_list
    assert QUOTED not in select.args[0] and QUOTED not in insert.args[0]
    assert select.kwargs["params"] == ("PRODUCT", "Category", QUOTED, "controller-0", "avg")
    assert insert.kwargs["params"] == ("PRODUCT", "Category", QUOTED, "controller-0", "avg", "group", None, "team", QUOTED)


def test_get_or_create_kpi_returns_existing_kpi_without_insert():
    """
    Tests that an existing KPI is returned by the lookup alone.
    """
    operation = make_operation(KpiOperation, [[(3,)]])

    assert operation.get_or_create_kpi("PRODUCT", "Category", "cpu", "controller-0", "avg", "group") == 3
    assert operation.database_operation_manager.execute_query.call_count == 1


def test_create_kpi_measure_passes_values_as_parameters():
    """
    Tests that the measurement insert passes details and notes as parameters.
    """
    operation = make_operation(KpiMeasureOperation, [[(42,)]])
    details = {"labels": [QUOTED]}

    measure_id = operation.create_kpi_measure(5, "session-uuid", 1.5, kpi_measure_details=details, collected_at="2026-01-01T00:00:00+00:00", notes=QUOTED)

    assert measure_id == 42
    call = operation.database_operation_manager.execute_query.call_args
    assert QUOTED not in call.args[0]
    assert call.kwargs["params"] == (5, "session-uuid", None, 1.5, json.dumps(details), None, "2026-01-01T00:00:00+00:00", QUOTED, None)
