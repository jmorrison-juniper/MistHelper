"""Render one license history snapshot as JSON, YAML, or lossless long-form CSV text."""

from __future__ import annotations

import csv
import io
import json
import logging
from typing import Any

import yaml

logger = logging.getLogger(__name__)  # Module logger for render progress.

CSV_COLUMNS: tuple[str, ...] = (
    "record_type",  # Kind of row: export, organization, subscription, amendment, a counter, or site usage.
    "org_id",  # Organization identifier from discovery.
    "org_name",  # Organization display name from discovery.
    "org_source",  # Access path from discovery.
    "record_id",  # Mist record identifier or site identifier.
    "subscription_id",  # Mist subscription identifier of a subscription row.
    "mist_order_id",  # Order identifier from the Mist subscription record. Not proven to equal a sales order number.
    "license_type",  # License type key, such as SUB-MAN.
    "quantity",  # Licenses in the record.
    "remaining_quantity",  # Licenses not yet used.
    "start_time_utc",  # Start time in ISO 8601 UTC.
    "start_time_epoch",  # Raw start epoch as Mist sent it.
    "end_time_utc",  # End time in ISO 8601 UTC.
    "end_time_epoch",  # Raw end epoch as Mist sent it.
    "created_time_utc",  # Creation time in ISO 8601 UTC.
    "modified_time_utc",  # Last change time in ISO 8601 UTC.
    "metric",  # Name of the counter section for a counter row.
    "value",  # Counter value, or the raw value when it is not a number.
    "status",  # Completeness of an organization row.
    "error",  # Generic failure text of an organization row.
    "raw_json",  # Complete source record or manifest, so the row can be restored.
)
_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")  # Characters that spreadsheets read as formulas.
_COUNTER_NAMES: dict[str, str] = {  # Map each counter section to its row kind.
    "entitled": "entitled",
    "summary": "summary",
    "usages": "usage",
    "fully_loaded": "fully_loaded",
}


class FormulaGuard:
    """Neutralize text that a spreadsheet would run as a formula."""

    @staticmethod
    def safe(value: Any) -> Any:
        """Prefix a formula-leading text with an apostrophe and return other values unchanged."""
        if not isinstance(value, str):  # Numbers and empty cells are not formulas.
            return value
        if value.lstrip(" \t\r\n").startswith(_FORMULA_PREFIXES):  # A spreadsheet would run this text.
            return "'" + value  # The apostrophe keeps the text inert when the operator opens the file.
        return value


def _dump(value: Any) -> str:
    """Serialize a value to stable ASCII JSON for the raw_json column."""
    return json.dumps(value, sort_keys=True, ensure_ascii=True, default=str)  # Stable keys keep reruns identical.


def _cell(value: Any) -> Any:
    """Convert one value into a CSV-safe cell."""
    if value is None:  # An absent value is an empty cell, not the text None.
        return ""
    if isinstance(value, bool) or isinstance(value, (int, float)):  # Numbers stay numbers.
        return value
    if isinstance(value, str):  # Text from Mist or the operator passes the formula guard.
        return FormulaGuard.safe(value)
    return FormulaGuard.safe(_dump(value))  # Nested values become JSON text, then pass the guard.


def _blank_row() -> dict[str, Any]:
    """Return one row with every fixed column set to an empty cell."""
    return dict.fromkeys(CSV_COLUMNS, "")


def _org_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """Return the organization columns that every row for one organization repeats."""
    return {"org_id": entry["org_id"], "org_name": entry["name"], "org_source": entry["source"]}


class CsvRowBuilder:
    """Turn one snapshot into the fixed long-form rows described in the data model."""

    @classmethod
    def rows(cls, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        """Return every row for the snapshot, in a stable order."""
        logger.info("Building CSV rows for %d organizations.", len(snapshot["organizations"]))  # Before the build.
        rows = [cls._export_row(snapshot)]  # One row carries the snapshot scope and attribution.
        for entry in snapshot["organizations"]:  # Each organization keeps its own block of rows.
            rows.extend(cls._organization_rows(entry))
        logger.debug("Built %d CSV rows.", len(rows))  # After the build.
        return [{column: _cell(row.get(column, "")) for column in CSV_COLUMNS} for row in rows]

    @staticmethod
    def _export_row(snapshot: dict[str, Any]) -> dict[str, Any]:
        """Keep the snapshot-level fields in one raw row."""
        row = _blank_row()  # Start from empty columns.
        row["record_type"] = "export"  # Identify the snapshot-level row.
        row["raw_json"] = _dump({key: value for key, value in snapshot.items() if key != "organizations"})
        return row

    @classmethod
    def _organization_rows(cls, entry: dict[str, Any]) -> list[dict[str, Any]]:
        """Return the organization row and every row that belongs to it."""
        rows = [cls._organization_row(entry)]  # Keep an organization row even when it has no licenses.
        rows.extend(cls._record_rows(entry, "licenses", "subscription"))  # Subscription rows.
        rows.extend(cls._record_rows(entry, "amendments", "amendment"))  # Amendment rows.
        for section, kind in _COUNTER_NAMES.items():  # Counter rows for each map.
            rows.extend(cls._counter_rows(entry, section, kind))
        rows.extend(cls._site_rows(entry))  # Site usage rows.
        return rows

    @staticmethod
    def _organization_row(entry: dict[str, Any]) -> dict[str, Any]:
        """Describe one organization with its completeness and its failed reads."""
        row = _blank_row() | _org_fields(entry)  # Start from the organization columns.
        manifest = entry["manifest"]  # Complete manifest of the two reads.
        row["record_type"] = "organization"  # Identify the organization row.
        row["status"] = "complete" if manifest["complete"] else "incomplete"  # Complete only when both reads are whole.
        errors = [manifest[source]["error"] for source in ("summary", "site_usage") if manifest[source]["error"]]
        row["error"] = "; ".join(errors)  # Join generic failure text from the two reads.
        row["raw_json"] = _dump({"manifest": manifest, "raw_summary": entry["raw_summary"]})  # Complete raw root.
        return row

    @staticmethod
    def _record_rows(entry: dict[str, Any], section: str, kind: str) -> list[dict[str, Any]]:
        """Return one row for each subscription or amendment record."""
        rows: list[dict[str, Any]] = []  # Collect rows for this record section.
        for record in entry[section]:  # Each record keeps its own identifiers and dates.
            row = _blank_row() | _org_fields(entry)  # Start from the organization columns.
            row.update(
                {
                    "record_type": kind,  # Subscription or amendment.
                    "record_id": record.get("id", ""),  # Mist identifier of the record.
                    "subscription_id": record.get("subscription_id", ""),  # Subscription identifier.
                    "mist_order_id": record.get("order_id", ""),  # Order identifier from Mist, labeled as such.
                    "license_type": record.get("type", ""),  # License type of the record.
                    "quantity": record.get("quantity", ""),  # Licenses in the record.
                    "remaining_quantity": record.get("remaining_quantity", ""),  # Licenses not yet used.
                    "start_time_utc": record.get("start_time_utc", ""),  # Derived UTC start.
                    "start_time_epoch": record.get("start_time", ""),  # Raw start epoch.
                    "end_time_utc": record.get("end_time_utc", ""),  # Derived UTC end.
                    "end_time_epoch": record.get("end_time", ""),  # Raw end epoch.
                    "created_time_utc": record.get("created_time_utc", ""),  # Derived UTC creation time.
                    "modified_time_utc": record.get("modified_time_utc", ""),  # Derived UTC change time.
                    "raw_json": _dump(record),  # Complete record, including the derived UTC fields.
                }
            )
            rows.append(row)
        return rows

    @staticmethod
    def _counter_rows(entry: dict[str, Any], section: str, kind: str) -> list[dict[str, Any]]:
        """Return one row for each key in a counter map."""
        rows: list[dict[str, Any]] = []  # Collect rows for this counter map.
        for key, value in entry[section].items():  # Each counter key keeps its own row.
            row = _blank_row() | _org_fields(entry)  # Start from the organization columns.
            row.update(
                {
                    "record_type": kind,  # Counter kind, such as summary or usage.
                    "license_type": key,  # License type that the counter describes.
                    "value": value if isinstance(value, (int, float)) and not isinstance(value, bool) else _dump(value),
                    "raw_json": _dump({"section": section, "key": key, "value": value}),  # Restorable copy.
                }
            )
            rows.append(row)
        return rows

    @staticmethod
    def _site_rows(entry: dict[str, Any]) -> list[dict[str, Any]]:
        """Return one row for each site usage record."""
        rows: list[dict[str, Any]] = []  # Collect site rows.
        for record in entry["site_usage"]:  # Each site keeps the complete raw record.
            row = _blank_row() | _org_fields(entry)  # Start from the organization columns.
            row.update(
                {
                    "record_type": "site_usage",  # Site usage kind.
                    "record_id": record.get("site_id", ""),  # Site identifier when Mist sends one.
                    "raw_json": _dump(record),  # Complete site record.
                }
            )
            rows.append(row)
        return rows


class LicenseHistoryWriter:
    """Render one snapshot in the requested format. No method here calls Mist."""

    @classmethod
    def render(cls, snapshot: dict[str, Any], file_format: str) -> str:
        """Return the text of one format for the snapshot."""
        logger.info("Rendering the license history snapshot as %s.", file_format)  # Before the render.
        renderers = {"json": cls._json, "yaml": cls._yaml, "csv": cls._csv}  # Supported formats only.
        text = renderers[file_format](snapshot)  # Unknown formats are rejected before this point.
        logger.debug("Rendered %d characters as %s.", len(text), file_format)  # After the render.
        return text

    @staticmethod
    def _json(snapshot: dict[str, Any]) -> str:
        """Return the snapshot as sorted, indented ASCII JSON."""
        return json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=True, default=str) + "\n"

    @staticmethod
    def _yaml(snapshot: dict[str, Any]) -> str:
        """Return the snapshot as block YAML with ASCII text."""
        text: str = yaml.safe_dump(
            snapshot, sort_keys=True, allow_unicode=False, default_flow_style=False
        )  # Block YAML text.
        return text

    @staticmethod
    def _csv(snapshot: dict[str, Any]) -> str:
        """Return the long-form CSV with a fixed header and LF line endings."""
        buffer = io.StringIO()  # In-memory text for the CSV writer.
        writer = csv.DictWriter(buffer, fieldnames=list(CSV_COLUMNS), lineterminator="\n")  # Fixed column order.
        writer.writeheader()  # Header first, so every file has the same columns.
        writer.writerows(CsvRowBuilder.rows(snapshot))  # One row for each fact.
        return buffer.getvalue()
