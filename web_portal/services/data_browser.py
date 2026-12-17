"""Data browser service for the MistHelper web portal.

Lists files in the data directory, previews CSV and SQLite content
with pagination, and enforces path traversal guards.
"""

import csv
import json
import logging
import math
import os
import sqlite3
from collections import deque
from contextlib import closing
from itertools import islice
from pathlib import Path

from src.mist.access.auth.operator.sessions.session_store import EXPORT_DIRECTORY_NAME
from src.operations.execution.firmware_policy.recovery.backup import BACKUP_DIRECTORY
from src.operations.protection.security import (
    CredentialRedactor,
)  # Reuse the shared credential classifier and redactor.
from web_portal.services.column_order import ColumnOrder  # Issue #3125: lead with the column that names the row.
from web_portal.services.row_sorter import RowSorter, SortSpec  # Issue #3047: order rows on the server.

logger = logging.getLogger(__name__)  # Use a module logger so records include this module name.
ALLOWED_EXTENSIONS = {".csv", ".db", ".sqlite", ".log", ".json"}

# The smallest page the preview returns. A zero page size divided by zero and
# returned 500 with a stack trace. See issue #1946.
MIN_PAGE_SIZE = 1

# The largest page the preview returns. SQLite reads a negative `LIMIT` as no
# limit, so a caller who sent -1 read the whole table in one response.
MAX_PAGE_SIZE = 200


class DataBrowserService:
    """Browse, preview, and download files from the data directory.

    All file access is restricted to the configured data directory
    to prevent path traversal attacks.
    """

    def __init__(self, data_dir: str):
        """Initialize with the absolute path to the data directory."""
        self._data_dir = os.path.abspath(data_dir)  # Listing code compares names against this path.
        self._real_data_dir = os.path.realpath(self._data_dir)  # Link-free root for the path guard.

    def list_files(self) -> list:
        """List all browsable files and directories in data dir."""
        if not os.path.isdir(self._data_dir):
            return []
        entries = []
        for item in os.scandir(self._data_dir):
            if item.name.startswith("."):
                continue
            entry = self._build_file_entry(item)
            if entry is not None:
                entries.append(entry)
        entries.sort(key=lambda e: e["last_modified"], reverse=True)
        return entries

    def preview_file(self, rel_path: str, page: int, per_page: int, search: str, sort: SortSpec | None = None) -> dict:
        """Preview a CSV, JSON, log, or return SQLite table list.

        Args:
            rel_path: The requested path inside the data directory.
            page: The 1-based page number.
            per_page: The page size.
            search: The filter text, or an empty string.
            sort: The requested column order, or None for the file order.
        """
        resolved = self.resolve_safe_path(rel_path)
        if resolved is None:
            return {"error": "File not found"}
        page, per_page = self._clamp_page_args(page, per_page)  # Bound the request on both ends.
        ext = os.path.splitext(resolved)[1].lower()
        if ext == ".csv":
            return self._preview_csv(resolved, page, per_page, search, sort)
        if ext in (".db", ".sqlite"):
            return self._list_sqlite_tables(resolved)
        if ext == ".json":
            return self._preview_json(resolved, page, per_page, search)
        if ext == ".log":
            return self._preview_log(resolved, page, per_page, search)
        return {"error": "Preview not supported for this file type"}

    def read_column_names(self, rel_path: str) -> list:
        """Return the column names of one preview file.

        Why:
            A sort request names a column by index. The route must refuse an
            index that the file does not hold, so it needs the column count
            before it builds the request.

        Args:
            rel_path: The requested path inside the data directory.

        Returns:
            The column names, or an empty list when the file cannot be read.
        """
        resolved = self.resolve_safe_path(rel_path)  # Never read outside the data directory.
        if resolved is None:  # A missing file holds no column.
            return []
        if os.path.splitext(resolved)[1].lower() != ".csv":  # Only the CSV path orders rows today.
            return []
        try:  # A damaged file must not raise into the route.
            with open(resolved, encoding="utf-8", errors="replace") as fh:
                return next(csv.reader(fh), [])
        except OSError as error:  # Report the cause and answer with no column.
            logger.warning("Could not read the column names of %s: %s", rel_path, error)
            return []

    def preview_sqlite_table(self, rel_path: str, table_name: str, page: int, per_page: int, search: str) -> dict:
        """Preview rows from a specific SQLite table."""
        resolved = self.resolve_safe_path(rel_path)
        if resolved is None:
            return {"error": "File not found"}
        if not self._is_valid_table_name(resolved, table_name):
            return {"error": "Table not found"}
        page, per_page = self._clamp_page_args(page, per_page)  # Bound the request on both ends.
        return self._preview_sqlite(resolved, table_name, page, per_page, search)

    @staticmethod
    def _clamp_page_args(page: int, per_page: int) -> tuple[int, int]:
        """Return a page number and a page size that both sit inside the bounds.

        The service owns this rule so that a new route cannot skip it.
        """
        # Clamp the size on both ends. A negative size reached SQLite as a
        # negative `LIMIT`, which SQLite reads as no limit at all.
        safe_per_page = max(MIN_PAGE_SIZE, min(per_page, MAX_PAGE_SIZE))
        # Clamp the page number to the first page. A page below one produced a
        # negative offset, which reads rows from the end of the list.
        safe_page = max(1, page)
        return safe_page, safe_per_page

    def resolve_safe_path(self, rel_path: str) -> str | None:
        """Resolve a request path to a real file inside the data directory.

        The method resolves every symbolic link before it compares the paths.
        A text prefix match cannot do that, because a link points anywhere.
        Return `None` when the request leaves the data directory, names a
        directory, or names a file type that the listing does not show.
        """
        logger.info("Data browser resolves a path request: %s", rel_path)
        candidate = os.path.realpath(os.path.join(self._data_dir, rel_path))  # Follow every link.
        # Append the separator to the root. Without the separator the path
        # "/app/data_backup" passes a bare check for the prefix "/app/data".
        root = os.path.join(self._real_data_dir, "")
        if not candidate.startswith(root):  # Refuse a target outside the data directory.
            logger.debug("Data browser refused a path outside the data directory: %s", rel_path)
            return None
        relative_parts = Path(candidate).relative_to(self._real_data_dir).parts
        if any(name in relative_parts for name in (BACKUP_DIRECTORY, EXPORT_DIRECTORY_NAME)):
            logger.warning("Data browser refused private data access")
            return None
        if not self._is_browsable_file(candidate):  # Refuse a directory or a hidden file type.
            logger.debug("Data browser refused a path that is not a browsable file: %s", rel_path)
            return None
        logger.debug("Data browser accepted the path request: %s", rel_path)
        return candidate

    @staticmethod
    def _is_browsable_file(candidate: str) -> bool:
        """Report whether a resolved path names a file the portal may serve."""
        if not os.path.isfile(candidate):  # A directory breaks `send_file` and leaks a stack trace.
            return False
        return os.path.splitext(candidate)[1].lower() in ALLOWED_EXTENSIONS  # Same rule as listing.

    def _build_file_entry(self, entry) -> dict | None:
        """Build metadata dict for a directory entry."""
        if EXPORT_DIRECTORY_NAME in Path(os.path.realpath(entry.path)).parts:
            return None
        if entry.is_dir():
            return {
                "name": entry.name,
                "path": entry.name,
                "size_bytes": 0,
                "last_modified": entry.stat().st_mtime,
                "file_type": "directory",
                "is_directory": True,
            }
        ext = os.path.splitext(entry.name)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return None
        stat = entry.stat()
        return {
            "name": entry.name,
            "path": entry.name,
            "size_bytes": stat.st_size,
            "last_modified": stat.st_mtime,
            "file_type": ext.lstrip("."),
            "is_directory": False,
        }

    def _preview_csv(self, filepath: str, page: int, per_page: int, search: str, sort: SortSpec | None = None) -> dict:
        """Read and paginate a CSV file, in file order or in a requested order."""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as fh:
                reader = csv.reader(fh)
                columns = next(reader, [])
                if sort is None:  # No sort keeps the streaming path, which holds no whole file.
                    return self._paginate_iter_rows(columns, reader, page, per_page, search)
                return self._paginate_sorted_rows(columns, reader, page, per_page, search, sort)
        except Exception as exc:
            return {"error": f"Failed to read CSV: {exc}"}

    def _paginate_sorted_rows(self, columns: list, rows, page: int, per_page: int, search: str, sort: SortSpec) -> dict:
        """Return one page of rows that the caller asked to order.

        A sort cannot stream, because the last row of a file can belong on the
        first page. This path therefore reads the matching rows into memory, up
        to the cap that ``RowSorter`` holds, and it reports a cut read.
        """
        columns, rows = self._lead_with_identity(columns, rows)  # Issue #3125: name the row before it is sorted.
        sorter = RowSorter()  # The sorter owns the cap and the key rule.
        search_lower = search.lower() if search else ""
        matching = (row for row in rows if not search_lower or self._row_matches(row, search_lower))
        held, truncated = sorter.collect(matching)  # Stop at the cap, so one file cannot exhaust the worker.
        ordered = sorter.sort(held, sort)
        total = len(ordered)
        total_pages = max(1, math.ceil(total / per_page))
        safe_page = max(1, min(page, total_pages))
        start = (safe_page - 1) * per_page
        page_rows = ordered[start : start + per_page]
        result = self._format_page_result(columns, page_rows, total, safe_page, per_page, total_pages)
        result["sorted_by"] = sort.column  # The browser confirms which column the server ordered.
        result["sort_dir"] = "desc" if sort.descending else "asc"
        if truncated:  # Never let a partial sort look complete, because that repeats the original defect.
            result["sort_truncated"] = True
            result["sort_limit"] = sorter.max_rows  # Name the cap, so the operator knows the covered span.
        return result

    def _preview_json(self, filepath: str, page: int, per_page: int, search: str) -> dict:
        """Read and paginate a JSON or JSONL file as tabular data."""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as fh:
                prefix = self._read_json_line_prefix(fh)  # Detect JSON Lines without parsing the first item twice.
                if prefix["is_json_lines"]:
                    state = self._new_json_line_state(page, per_page, search)  # Keep only bounded preview state.
                    self._add_json_line_item(state, prefix["first_item"])  # Reuse the first parsed JSON Lines item.
                    self._add_remaining_json_lines(state, fh)  # Continue from the second JSON Lines record.
                    return self._format_json_lines_preview(state)  # Format the same response as the old path.
                data = json.load(fh)
        except json.JSONDecodeError as error:
            logger.error("JSON preview parsing failed: %s", error)
            return {"error": f"Failed to read JSON: {error.msg} (line {error.lineno}, column {error.colno})"}
        except Exception as error:
            logger.error("JSON preview failed while reading the selected result.", exc_info=error)
            return {"error": "Failed to read JSON: Cannot read the selected result file."}
        return self._paginate_json_data(data, page, per_page, search)

    @staticmethod
    def _read_json_line_prefix(fh) -> dict:
        """Read enough prefix data to detect JSON Lines without duplicate parse work."""
        import json

        while True:
            line = fh.readline()  # Use readline so tell() remains valid on Windows text streams.
            if not line:
                fh.seek(0)
                return {"is_json_lines": False, "first_item": None}
            stripped = line.strip()
            if not stripped:
                continue
            try:
                first_item = json.loads(stripped)  # Parse the first item once for the JSON Lines path.
            except json.JSONDecodeError:
                fh.seek(0)
                return {"is_json_lines": False, "first_item": None}
            while True:
                position = fh.tell()  # Preserve the next record start so the stream can continue there.
                next_line = fh.readline()
                if not next_line:
                    fh.seek(0)
                    return {"is_json_lines": False, "first_item": None}
                if next_line.strip():
                    fh.seek(position)
                    return {"is_json_lines": True, "first_item": first_item}

    def _preview_json_lines(self, fh, page: int, per_page: int, search: str) -> dict:
        """Read and paginate JSON Lines after the JSON parser rejects the file."""
        preview = self._paginate_json_line_items(fh, page, per_page, search)
        return self._format_json_lines_preview(preview)

    def _format_json_lines_preview(self, preview: dict) -> dict:
        """Format a JSON Lines preview after the stream has been parsed."""
        if preview["count"] == 1:
            return self._paginate_json_data(
                preview["first_item"], preview["page"], preview["per_page"], preview["search"]
            )
        if not isinstance(preview["first_item"], dict):
            return self._paginate_json_data(preview["items"], preview["page"], preview["per_page"], preview["search"])
        return self._build_paginated_result(
            preview["columns"],
            preview["page_rows"],
            preview["last_rows"],
            preview["total"],
            preview["page"],
            preview["per_page"],
        )

    def _paginate_json_line_items(self, fh, page: int, per_page: int, search: str) -> dict:
        """Parse JSON Lines once and keep only the requested object rows."""
        state = self._new_json_line_state(page, per_page, search)
        self._add_remaining_json_lines(state, fh)  # Parse the stream with the same state used by prefix detection.
        return state

    def _add_remaining_json_lines(self, state: dict, fh) -> None:
        """Parse the rest of a JSON Lines stream into the bounded page state."""
        import json

        loads = json.loads  # Keep the hot decoder lookup local for each JSON Lines record.
        columns = state["columns"]  # Reuse the column list while the stream adds new keys.
        seen = state["seen"]  # Reuse the key index while the stream adds new columns.
        count = state["count"]  # Keep the total JSON item count in a local variable.
        total = state["total"]  # Keep the matching row count in a local variable.
        page_rows = state["page_rows"]  # Keep requested rows in a local variable for the hot loop.
        last_rows = state["last_rows"]  # Keep the fallback tail in a local variable for the hot loop.
        search_lower = state["search_lower"]  # Keep the filter term in a local variable for the hot loop.
        requested_start = state["requested_start"]  # Keep the start offset in a local variable for the hot loop.
        requested_end = state["requested_end"]  # Keep the end offset in a local variable for the hot loop.
        for line in fh:
            if not line.strip():
                continue
            item = loads(line)  # Parse one JSON Lines item and do not keep the raw line.
            if count == 0:
                state["first_item"] = item  # Preserve the single-item fallback rule.
            if not isinstance(state["first_item"], dict):
                state["items"].append(item)  # Preserve the old non-object JSON Lines behavior.
                count += 1
                continue
            if not isinstance(item, dict):
                item.get("")  # Raise the same AttributeError that the previous path raised.
            for key in item:
                if key not in seen:
                    seen[key] = len(seen)
                    columns.append(key)
                    self._extend_saved_json_rows(state, columns)  # Align saved rows when a late key appears.
            row = []  # Build one row for output and search without a second pass.
            matches_search = not search_lower  # Empty search always matches the row.
            for column in columns:
                cell = str(item.get(column, ""))  # Match the existing string conversion rule.
                row.append(cell)  # Keep the converted cell for the response row.
                if search_lower and search_lower in cell.lower():
                    matches_search = True  # Preserve case-insensitive substring search in any cell.
            if not matches_search:
                count += 1
                continue
            if requested_start <= total < requested_end:
                page_rows.append(row)  # Keep the requested page for the response.
            elif total < requested_start:
                last_rows.append(row)  # Keep a fallback tail only before the requested page starts.
            total += 1
            count += 1
        state["count"] = count  # Store the final item count for fallback decisions.
        state["total"] = total  # Store the final matching row count for page metadata.

    @staticmethod
    def _extend_saved_json_rows(state: dict, columns: list) -> None:
        """Extend saved JSON Lines rows when a later object adds a column."""
        for saved_row in list(state["last_rows"]) + state["page_rows"]:
            if len(saved_row) < len(columns):
                saved_row.extend([""] * (len(columns) - len(saved_row)))

    @staticmethod
    def _new_json_line_state(page: int, per_page: int, search: str) -> dict:
        """Create the mutable state for a JSON Lines preview."""
        return {
            "columns": [],
            "count": 0,
            "first_item": None,
            "items": [],
            "last_rows": deque(maxlen=per_page),
            "page": page,
            "page_rows": [],
            "per_page": per_page,
            "requested_end": page * per_page,
            "requested_start": (page - 1) * per_page,
            "search": search,
            "search_lower": search.lower() if search else "",
            "seen": {},
            "total": 0,
        }

    def _add_json_line_item(self, state: dict, item) -> None:
        """Add one parsed JSON Lines item to the preview state."""
        if state["count"] == 0:
            state["first_item"] = item
        if not isinstance(state["first_item"], dict):
            state["items"].append(item)
            state["count"] += 1
            return
        if not isinstance(item, dict):
            item.get("")
        self._extend_json_columns(state, item)
        row = [str(item.get(col, "")) for col in state["columns"]]
        self._add_json_line_row(state, row)
        state["count"] += 1

    @staticmethod
    def _extend_json_columns(state: dict, item) -> None:
        """Add new object keys and extend saved rows with blank cells."""
        seen = state["seen"]  # Reuse the dictionary so each JSON Lines row avoids a copy.
        added_column = False
        for key in item:
            if key not in seen:
                seen[key] = len(seen)
                state["columns"].append(key)
                added_column = True
        if not added_column:
            return
        for saved_row in list(state["last_rows"]) + state["page_rows"]:
            if len(saved_row) < len(state["columns"]):
                saved_row.extend([""] * (len(state["columns"]) - len(saved_row)))

    def _add_json_line_row(self, state: dict, row: list) -> None:
        """Add a matching JSON Lines row to the page state."""
        search_lower = state["search_lower"]
        if search_lower and not self._row_matches(row, search_lower):
            return
        if state["requested_start"] <= state["total"] < state["requested_end"]:
            state["page_rows"].append(row)
        state["last_rows"].append(row)
        state["total"] += 1

    def _paginate_json_data(self, data, page: int, per_page: int, search: str) -> dict:
        """Convert JSON data to rows while building only the requested page."""
        if isinstance(data, list) and data and isinstance(data[0], dict):
            columns = self._json_columns(data)
            rows = ([str(item.get(col, "")) for col in columns] for item in data)
            return self._paginate_iter_rows(columns, rows, page, per_page, search)
        if isinstance(data, dict):
            rows = ([str(key), str(value)] for key, value in data.items())
            return self._paginate_iter_rows(["Key", "Value"], rows, page, per_page, search)
        return self._paginate_iter_rows(["Content"], [[str(data)]], page, per_page, search)

    @staticmethod
    def _json_columns(data: list) -> list:
        """Return JSON object columns in first-seen order."""
        seen = {}
        for item in data:
            for key in item:
                if key not in seen:
                    seen[key] = len(seen)
        return sorted(seen, key=lambda key: seen[key])

    def _parse_json_or_jsonl(self, content: str):
        """Parse standard JSON, falling back to JSONL (one object per line)."""
        import json

        try:
            return json.loads(content)
        except json.JSONDecodeError:
            items = []
            for line in content.splitlines():
                stripped = line.strip()
                if stripped:
                    items.append(json.loads(stripped))
            return items if len(items) != 1 else items[0]

    def _json_to_rows(self, data) -> tuple:
        """Convert JSON data to a list of rows and column headers."""
        if isinstance(data, list) and data and isinstance(data[0], dict):
            columns = self._json_columns(data)
            rows = [[str(item.get(col, "")) for col in columns] for item in data]
            return rows, columns
        if isinstance(data, dict):
            return [[str(k), str(v)] for k, v in data.items()], ["Key", "Value"]
        return [[str(data)]], ["Content"]

    def _preview_log(self, filepath: str, page: int, per_page: int, search: str) -> dict:
        """Read and paginate a log file as line-by-line preview."""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as fh:
                if search:
                    rows = self._matching_log_rows(fh, search.lower())
                    return self._paginate_iter_rows(["Line", "Content"], rows, page, per_page, "")
                rows = ([str(i + 1), line.rstrip("\n")] for i, line in enumerate(fh))
                return self._paginate_iter_rows(["Line", "Content"], rows, page, per_page, "")
        except Exception as exc:
            return {"error": f"Failed to read log: {exc}"}

    @staticmethod
    def _matching_log_rows(fh, search_lower: str):
        """Yield log rows that match the lower-case search term."""
        for index, line in enumerate(fh):
            line_text = line.rstrip("\n")
            line_number = str(index + 1)
            if search_lower in line_number.lower() or search_lower in line_text.lower():
                yield [line_number, line_text]

    def _paginate_rows(self, columns: list, rows: list, page: int, per_page: int) -> dict:
        """Return a paginated slice of rows with metadata."""
        total = len(rows)
        total_pages = max(1, math.ceil(total / per_page))
        page = max(1, min(page, total_pages))
        start = (page - 1) * per_page
        return {
            "columns": columns,
            "rows": rows[start : start + per_page],
            "total_rows": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
        }

    @staticmethod
    def _lead_with_identity(columns: list, rows):
        """Return the header and the rows arranged to lead with the identity column.

        Issue #3125: a preview took its order from the file, and an exporter
        writes the keys alphabetically. The `name` column therefore sat past
        several template identifiers, and a reader could not tell which entity
        each row described without scrolling sideways.

        The header and every row move together, so a column index still selects
        the same value. The caller applies this before it sorts, because the
        browser sends the index of the column a person clicked.
        """
        plan = ColumnOrder.plan(list(columns))  # A record with no identity column yields None.
        if plan is None:
            return columns, rows  # Keep the file order, and add no work to the stream.
        return plan.apply(columns), plan.apply_to_rows(rows)

    def _paginate_iter_rows(self, columns: list, rows, page: int, per_page: int, search: str) -> dict:
        """Return a page from a row stream and count every matching row."""
        columns, rows = self._lead_with_identity(columns, rows)  # Issue #3125: name the row in the first column.
        if not search:
            return self._paginate_unfiltered_iter_rows(columns, rows, page, per_page)
        requested_page = page
        requested_start = (requested_page - 1) * per_page
        requested_end = requested_start + per_page
        page_rows = []
        last_rows = deque(maxlen=per_page)
        total = 0
        search_lower = search.lower() if search else ""
        for row in rows:
            if search_lower and not self._row_matches(row, search_lower):
                continue
            if requested_start <= total < requested_end:
                page_rows.append(row)
            elif total < requested_start:
                last_rows.append(row)
            total += 1
        total_pages = max(1, math.ceil(total / per_page))
        page = max(1, min(requested_page, total_pages))
        if requested_page > total_pages:
            last_page_size = total % per_page or per_page
            page_rows = list(last_rows)[-last_page_size:] if total else []
        return self._format_page_result(columns, page_rows, total, page, per_page, total_pages)

    def _paginate_unfiltered_iter_rows(self, columns: list, rows, page: int, per_page: int) -> dict:
        """Return a page from an unfiltered row stream and count all rows."""
        requested_page = page
        requested_start = (requested_page - 1) * per_page
        skipped_rows = 0
        last_rows = deque(maxlen=per_page)
        for row in islice(rows, requested_start):
            last_rows.append(row)
            skipped_rows += 1
        page_rows = list(islice(rows, per_page))
        total = skipped_rows + len(page_rows)
        for _row in rows:  # Count the remaining rows without saving them in the common page path.
            total += 1
        total_pages = max(1, math.ceil(total / per_page))
        page = max(1, min(requested_page, total_pages))
        if requested_page > total_pages:
            last_page_size = total % per_page or per_page
            page_rows = list(last_rows)[-last_page_size:] if total else []
        return self._format_page_result(columns, page_rows, total, page, per_page, total_pages)

    def _build_paginated_result(
        self,
        columns: list,
        page_rows: list,
        last_rows: deque,
        total: int,
        page: int,
        per_page: int,
    ) -> dict:
        """Format a streamed page after all rows are counted."""
        total_pages = max(1, math.ceil(total / per_page))
        safe_page = max(1, min(page, total_pages))
        if page > total_pages:
            last_page_size = total % per_page or per_page
            page_rows = list(last_rows)[-last_page_size:] if total else []
        return self._format_page_result(columns, page_rows, total, safe_page, per_page, total_pages)

    @staticmethod
    def _format_page_result(
        columns: list,
        page_rows: list,
        total: int,
        page: int,
        per_page: int,
        total_pages: int,
    ) -> dict:
        """Build the response dictionary for one preview page."""
        safe_rows = DataBrowserService._redact_preview_rows(
            columns, page_rows
        )  # Remove secrets before JSON leaves Flask.
        return {
            "columns": columns,
            "rows": safe_rows,
            "total_rows": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
        }

    @staticmethod
    def _redact_preview_rows(columns: list, page_rows: list) -> list:
        """Return preview rows with credential fields masked for the browser."""
        if not page_rows:  # An empty page has no row value to redact.
            return page_rows  # Keep the existing empty result shape unchanged.
        if columns == ["Key", "Value"]:  # The JSON object fallback stores field names in the first column.
            return DataBrowserService._redact_key_value_preview_rows(page_rows)  # Redact the value, not the field name.
        logger.info("Redacting browser preview rows for %d column(s)", len(columns))  # Log the action, not the values.
        records = [
            DataBrowserService._preview_row_to_record(columns, row) for row in page_rows
        ]  # Match the redactor input.
        safe_records = CredentialRedactor.redact_records(records)  # Reuse the repository-wide credential redactor.
        safe_rows = [  # Rebuild the row shape that the browser already renders.
            DataBrowserService._preview_record_to_row(columns, row, safe_record)
            for row, safe_record in zip(page_rows, safe_records, strict=True)
        ]
        logger.debug("Redacted %d browser preview row(s)", len(safe_rows))  # Report the count, never a row value.
        return safe_rows  # Hand the browser only masked credential cells.

    @staticmethod
    def _redact_key_value_preview_rows(page_rows: list) -> list:
        """Return JSON object fallback rows with credential values masked."""
        logger.info("Redacting browser key-value preview rows for %d row(s)", len(page_rows))  # Log only the row count.
        records = [
            DataBrowserService._key_value_row_to_record(row) for row in page_rows
        ]  # Shape rows for the redactor.
        safe_records = CredentialRedactor.redact_records(
            records
        )  # Reuse the shared key classifier and redaction marker.
        safe_rows = [  # Keep the display shape that says which field exists.
            DataBrowserService._key_value_record_to_row(row, safe_record)
            for row, safe_record in zip(page_rows, safe_records, strict=True)
        ]
        logger.debug("Redacted %d browser key-value preview row(s)", len(safe_rows))  # Report the count only.
        return safe_rows  # Return field names plus masked credential values.

    @staticmethod
    def _key_value_row_to_record(row: list) -> dict:
        """Convert a JSON object fallback row to a one-field record."""
        key = str(row[0]) if row else ""  # The first cell is the JSON field name.
        value = row[1] if len(row) > 1 else ""  # The second cell is the value that may hold a secret.
        return {key: value}  # Let CredentialRedactor decide whether the key is sensitive.

    @staticmethod
    def _key_value_record_to_row(row: list, safe_record: dict) -> list:
        """Convert one redacted JSON object record back to a key-value row."""
        if not row:  # A ragged row with no key must stay visible as an empty row.
            return row  # Preserve the existing odd shape instead of inventing a key.
        key = str(row[0])  # Keep the field name visible so the operator knows what exists.
        safe_value = safe_record.get(key, row[1] if len(row) > 1 else "")  # Use the redacted value when one exists.
        return [row[0], safe_value] + list(row[2:])  # Preserve any extra ragged cells after the value.

    @staticmethod
    def _preview_row_to_record(columns: list, row: list) -> dict:
        """Convert one preview row to a dictionary for the shared redactor."""
        return {
            str(column): row[index] if index < len(row) else "" for index, column in enumerate(columns)
        }  # Preserve short rows.

    @staticmethod
    def _preview_record_to_row(columns: list, row: list, safe_record: dict) -> list:
        """Convert a redacted dictionary back to the preview row shape."""
        return [  # Preserve row order because the browser pairs each cell with the header at the same index.
            safe_record.get(str(column), row[index] if index < len(row) else "") for index, column in enumerate(columns)
        ] + list(
            row[len(columns) :]
        )  # Preserve extra cells from a ragged row instead of deleting them.

    def _filter_rows(self, rows: list, search: str) -> list:
        """Filter rows by search string (case-insensitive)."""
        if not search:
            return rows
        search_lower = search.lower()
        return [row for row in rows if self._row_matches(row, search_lower)]

    @staticmethod
    def _row_matches(row: list, search_lower: str) -> bool:
        """Report whether a lower-case search term matches any cell."""
        return any(search_lower in cell.lower() for cell in row)

    def _list_sqlite_tables(self, filepath: str) -> dict:
        """List tables and metadata in a SQLite database."""
        try:
            # WHY: closing() releases the handle on the error path too (issue #1901).
            with closing(sqlite3.connect(f"file:{filepath}?mode=ro", uri=True)) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
                tables = []
                for (name,) in cursor.fetchall():
                    info = self._get_table_info(conn, name)
                    tables.append(info)
                return {"tables": tables}
        except Exception as exc:
            return {"error": f"Failed to read SQLite: {exc}"}

    def _get_table_info(self, conn, table_name: str) -> dict:
        """Get row count and column names for a SQLite table.

        table_name MUST come from sqlite_master (internal) or be
        validated by _is_valid_table_name before calling this method.
        """
        cursor = conn.cursor()
        cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')  # nosec B608 — table_name validated
        row_count = cursor.fetchone()[0]
        cursor.execute(f'PRAGMA table_info("{table_name}")')  # nosec B608 — table_name validated
        columns = [row[1] for row in cursor.fetchall()]
        return {
            "table_name": table_name,
            "row_count": row_count,
            "column_names": columns,
        }

    def _is_valid_table_name(self, filepath: str, table_name: str) -> bool:
        """Validate table_name exists in the database to prevent SQL injection."""
        try:
            # WHY: closing() releases the handle on the error path too (issue #1901).
            with closing(sqlite3.connect(f"file:{filepath}?mode=ro", uri=True)) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                    (table_name,),
                )
                return cursor.fetchone() is not None
        except Exception:
            return False

    def _preview_sqlite(self, filepath: str, table_name: str, page: int, per_page: int, search: str) -> dict:
        """Read and paginate rows from a SQLite table."""
        try:
            # WHY: closing() releases the handle on the error path too (issue #1901).
            with closing(sqlite3.connect(f"file:{filepath}?mode=ro", uri=True)) as conn:
                cursor = conn.cursor()
                cursor.execute(f'PRAGMA table_info("{table_name}")')  # nosec B608 — validated
                col_info = cursor.fetchall()
                if not col_info:
                    return {"error": "Table not found"}
                columns = [row[1] for row in col_info]
                return self._query_sqlite_page(conn, table_name, columns, page, per_page, search)
        except Exception as exc:
            return {"error": f"Failed to read SQLite table: {exc}"}

    def _query_sqlite_page(self, conn, table_name: str, columns: list, page: int, per_page: int, search: str) -> dict:
        """Execute paginated query on a SQLite table."""
        cursor = conn.cursor()
        if search:
            where = " OR ".join(f'CAST("{col}" AS TEXT) LIKE ?' for col in columns)
            pattern = f"%{search}%"
            params = [pattern] * len(columns)
            cursor.execute(f'SELECT COUNT(*) FROM "{table_name}" WHERE {where}', params)  # nosec B608 — validated
            total = cursor.fetchone()[0]
            offset = (max(1, min(page, max(1, math.ceil(total / per_page)))) - 1) * per_page
            cursor.execute(
                f'SELECT * FROM "{table_name}" WHERE {where} LIMIT ? OFFSET ?',  # nosec B608
                params + [per_page, offset],
            )
        else:
            cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')  # nosec B608 — validated
            total = cursor.fetchone()[0]
            total_pages = max(1, math.ceil(total / per_page))
            page = max(1, min(page, total_pages))
            offset = (page - 1) * per_page
            cursor.execute(
                f'SELECT * FROM "{table_name}" LIMIT ? OFFSET ?',  # nosec B608
                [per_page, offset],
            )
        rows = [list(row) for row in cursor.fetchall()]
        total_pages = max(1, math.ceil(total / per_page))
        return {
            "columns": columns,
            "rows": rows,
            "total_rows": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
        }
