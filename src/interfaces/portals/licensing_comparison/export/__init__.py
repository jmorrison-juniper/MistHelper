"""Build formula-safe CSV data and download it from the shared data directory."""

from __future__ import annotations

__lazy_modules__ = (  # The operator worker imports license commands before login, but only CSV requests need these.
    "flask",
    "src.operations.exporting.export.data_exporter",
    "web_portal.services.data_browser",
)

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeGuard
from uuid import uuid4

from flask import Response, send_file

from src.foundation.models.dataclasses.export_backend_options import ExportBackendOptions
from src.operations.exporting.export.data_exporter import DataExporter
from web_portal.services.data_browser import DataBrowserService

logger = logging.getLogger(__name__)
SOURCE_ATTRIBUTION = (
    "MistOrgLicensingComparison by jmorrison-juniper is licensed under "
    "CC BY-NC-SA 4.0 (https://creativecommons.org/licenses/by-nc-sa/4.0/)."
)


class ComparisonExportRows:
    """Validate the visible report and neutralize spreadsheet formulas."""

    _base_columns = ["Organization", "Status", "APs", "Switches", "Gateways", "Total devices"]

    @staticmethod
    def _safe_cell(value: Any) -> Any:
        """Neutralize formula markers in text cells before CSV export."""
        if not isinstance(value, str):
            return value
        if re.fullmatch(r"-(?:\d+|\d{1,3}(?:,\d{3})+)", value):
            return " " + value
        if value == "-":
            return value
        # Spreadsheet formula prefixes must remain inert when an operator opens the CSV.
        if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    @classmethod
    def valid_columns(cls, columns: Any) -> TypeGuard[list[str]]:
        """Accept only the visible inventory columns and unique license names."""
        return (
            isinstance(columns, list)
            and columns[:6] == cls._base_columns
            and all(isinstance(name, str) and re.fullmatch(r"[A-Z0-9_-]{1,32}", name) for name in columns[6:])
            and len(columns) == len(set(columns))
        )

    @classmethod
    def _row(cls, cells: Any, columns: list[str]) -> dict[str, Any] | None:
        """Preserve text cells and license pairs without accepting nested objects."""
        if not isinstance(cells, list) or len(cells) != len(columns):
            return None
        if not all(isinstance(value, str) for value in cells) or not cells[0].strip():
            return None
        row = {
            column: (" " if index >= 6 and "/" in value else "") + cls._safe_cell(value)
            for index, (column, value) in enumerate(zip(columns, cells, strict=True))
        }
        return {**row, "source_attribution": SOURCE_ATTRIBUTION}

    @classmethod
    def build(cls, payload: Any) -> tuple[list[dict[str, Any]], str | None]:
        """Build CSV rows only from a validated, non-empty visible report."""
        if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list) or not payload["rows"]:
            return [], "The comparison has no exportable rows."
        columns = payload.get("columns")
        if not cls.valid_columns(columns):
            return [], "The comparison columns are invalid."
        logger.info("Preparing %d licensing comparison rows for CSV export.", len(payload["rows"]))
        rows: list[dict[str, Any]] = []
        for result in payload["rows"]:
            row = cls._row(result, columns)
            if row is None:
                return [], "Each comparison row must contain a name and one text cell for each column."
            rows.append(row)
        logger.debug("Prepared %d licensing comparison CSV rows.", len(rows))
        return rows, None


class CsvExportService:
    """Write and resolve a CSV through the existing data services."""

    def __init__(self, data_dir: Path) -> None:
        """Keep all export paths inside the configured data directory."""
        self.data_dir = data_dir.resolve()

    def _persist(self, rows: list[dict[str, Any]], target: Path) -> bool:
        """Use the shared exporter without writing operator rows to a database."""
        return DataExporter.write_with_format_selection(
            rows,
            str(target),
            api_function_name=None,  # type: ignore[arg-type]  # CSV-only output must not mirror session input to a database.
            fieldnames=list(rows[0]),
            backend_options=ExportBackendOptions(format_override="csv"),
        )

    def resolve_download(self, filename: str) -> Path | None:
        """Resolve the CSV through the data browser's path guard."""
        resolved = DataBrowserService(str(self.data_dir)).resolve_safe_path(filename)
        return Path(resolved) if resolved is not None else None

    def write(self, rows: list[dict[str, Any]]) -> tuple[Response | None, str | None]:
        """Persist a request-scoped CSV and prepare its safe download response."""
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        filename = f"mist_org_licensing_comparison_{timestamp}_{uuid4().hex[:8]}.csv"
        target = self.data_dir / filename
        logger.info("Writing %d licensing comparison rows to CSV.", len(rows))
        if not self._persist(rows, target):
            logger.error("The licensing comparison CSV write failed.")
            return None, "The CSV export failed. Try again."
        resolved = self.resolve_download(filename)
        if resolved is None:
            logger.error("The licensing comparison CSV could not be resolved below the data directory.")
            return None, "The CSV export could not be read from the data directory."
        logger.debug("Prepared the licensing comparison CSV download.")
        return send_file(Path(resolved), as_attachment=True, download_name=filename, mimetype="text/csv"), None
