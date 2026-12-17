"""Test visible comparison reports without endpoint-object CSV cells."""

from typing import Any

import pytest

from src.interfaces.portals.licensing_comparison.export import ComparisonExportRows

COLUMNS = ["Organization", "Status", "APs", "Switches", "Gateways", "Total devices", "SUB-MAN"]


def test_export_preserves_visible_values_and_license_attribution() -> None:
    """Preserve readable cells and license pairs rather than raw endpoint objects."""
    payload = {
        "columns": COLUMNS,
        "rows": [
            ['Org "North", Inc', "partial", "Unavailable", "1", "0", "Unavailable", "8 / 10"],
            ["TOTAL", "1 organizations", "Unavailable (incomplete)", "1", "0", "Unavailable", "8 / 10"],
            ["REMAINING", "Purchased minus entitled", "-", "-", "-", "-", "-2"],
        ],
    }
    rows, error = ComparisonExportRows.build(payload)
    assert error is None
    assert rows[0]["Organization"] == 'Org "North", Inc'
    assert rows[0]["APs"] == "Unavailable"
    assert rows[0]["SUB-MAN"] == " 8 / 10"
    assert rows[1]["Organization"] == "TOTAL"
    assert rows[2]["SUB-MAN"] == " -2"
    assert "CC BY-NC-SA 4.0" in rows[0]["source_attribution"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"columns": COLUMNS, "rows": []},
        {"columns": COLUMNS, "rows": [["Missing cells"]]},
        {"columns": COLUMNS, "rows": [["Nested", {}, "0", "0", "0", "0", "0 / 0"]]},
        {"columns": COLUMNS + ["SUB-MAN"], "rows": [["x"] * 8]},
        {"columns": COLUMNS[:6] + ["=BAD"], "rows": [["x"] * 7]},
        {"columns": COLUMNS, "rows": [[True, "ok", "0", "0", "0", "0", "0 / 0"]]},
        {"results": [{"name": "Obsolete raw response"}]},
    ],
)
def test_export_rejects_malformed_reports(payload: Any) -> None:
    """Reject invalid dimensions, columns, and nested cells before file output."""
    rows, error = ComparisonExportRows.build(payload)
    assert rows == []
    assert isinstance(error, str) and error != ""


@pytest.mark.parametrize("name", ["=SUM(1,2)", "\t+SUM(1,2)", "-2+3", "@SUM(1,2)", " \r=1"])
def test_export_neutralizes_formula_names(name: str) -> None:
    """Preserve formula defense while allowing negative remaining text."""
    rows, error = ComparisonExportRows.build(
        {"columns": COLUMNS, "rows": [[name, "success", "0", "0", "0", "0", "0 / 0"]]}
    )
    assert error is None
    assert rows[0]["Organization"] == "'" + name
