"""Verify complete, owner-contained export files before publishing download links."""

from pathlib import Path
from typing import Any

import pytest
from flask import Flask

from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_bridge import OperatorHistoryFiles
from web_portal.routes.data import data_bp
from web_portal.services.data_browser import DataBrowserService
from web_portal.services.output_scan import OutputFileScanner


@pytest.mark.parametrize("filename", ["snapshot.json", "snapshot.csv", "handoff_organizations_12345678.json"])
@pytest.mark.parametrize("content", [b"", b"bad json", b"{}"])
def test_shared_data_browser_refuses_private_operator_exports(tmp_path: Path, filename: str, content: bytes) -> None:
    """The generic portal must not provide a second route around operator ownership."""
    relative = Path("operator_exports") / "private-worker" / filename
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_bytes(content)
    browser = DataBrowserService(str(tmp_path))
    assert browser.resolve_safe_path(str(relative)) is None
    assert browser.preview_file(str(relative), 1, 20, "") == {"error": "File not found"}
    assert "operator_exports" not in {entry["name"] for entry in browser.list_files()}
    app = Flask(__name__)
    app.config["DATA_DIR"] = str(tmp_path)
    app.register_blueprint(data_bp)
    with app.test_client() as client:
        for operation in ("preview", "download"):
            response = client.get(f"/api/data/{operation}/{relative.as_posix()}")
            assert response.status_code == 404
            assert response.json == {"error": "File not found"}
        assert client.get("/api/data/files").json == {"files": [], "total_count": 0}


def test_generic_operation_scan_omits_private_operator_exports(tmp_path: Path) -> None:
    """A concurrent generic operation must not advertise private export or handoff paths."""
    scanner = OutputFileScanner(str(tmp_path))
    scanner.snapshot()
    directory = tmp_path / "operator_exports" / "private-worker"
    directory.mkdir(parents=True)
    (directory / "snapshot.json").write_text("{}", encoding="utf-8")
    (directory / "handoff_organizations_12345678.json").write_text("{}", encoding="utf-8")
    (tmp_path / "public.csv").write_text("organization\npublic\n", encoding="utf-8")
    assert scanner.changed_files() == ["public.csv"]


@pytest.mark.parametrize("file_format", ["json", "yaml", "csv"])
def test_complete_file_metadata_is_accepted(tmp_path: Path, file_format: str) -> None:
    """Keep the worker metadata only when the complete file matches it."""
    filename = f"mist_org_license_history_20261217T000000Z_12345678.{file_format}"
    content = b"{}"
    (tmp_path / filename).write_bytes(content)
    entries = [{"filename": filename, "format": file_format, "bytes": len(content), "private": "omit"}]
    assert OperatorHistoryFiles.validate(entries, tmp_path, [file_format]) == [
        {"filename": filename, "format": file_format, "bytes": 2}
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"filename": "../mist_org_license_history_20261217T000000Z_12345678.json"},
        {"filename": "other.json"},
        {"format": "yaml"},
        {"bytes": True},
        {"bytes": 0},
        {"bytes": -1},
        {"bytes": 3},
    ],
)
def test_incomplete_or_invalid_metadata_is_refused(tmp_path: Path, changes: dict[str, Any]) -> None:
    """Do not publish a file with a changed name, format, or size."""
    filename = "mist_org_license_history_20261217T000000Z_12345678.json"
    (tmp_path / filename).write_bytes(b"{}")
    entry = {"filename": filename, "format": "json", "bytes": 2, **changes}
    with pytest.raises(LicenseHistoryError) as raised:
        OperatorHistoryFiles.validate([entry], tmp_path, ["json"])
    assert raised.value.message == "export_incomplete"
    assert raised.value.status == 502


@pytest.mark.parametrize("entries", [None, [], ["not-metadata"]])
def test_missing_file_metadata_is_refused(tmp_path: Path, entries: object) -> None:
    """A successful worker result must contain usable file metadata."""
    with pytest.raises(LicenseHistoryError, match="export_incomplete"):
        OperatorHistoryFiles.validate(entries, tmp_path, ["json"])


def test_another_owner_directory_cannot_supply_a_file(tmp_path: Path) -> None:
    """The same generated filename does not give access to another owner's file."""
    first_owner = tmp_path / "first-owner"
    second_owner = tmp_path / "second-owner"
    first_owner.mkdir()
    second_owner.mkdir()
    filename = "mist_org_license_history_20261217T000000Z_12345678.json"
    (second_owner / filename).write_bytes(b"{}")
    with pytest.raises(LicenseHistoryError, match="export_incomplete"):
        OperatorHistoryFiles.validate([{"filename": filename, "format": "json", "bytes": 2}], first_owner, ["json"])


def test_all_requested_formats_are_required(tmp_path: Path) -> None:
    """Duplicate JSON files cannot stand in for a missing YAML file."""
    filename = "mist_org_license_history_20261217T000000Z_12345678.json"
    (tmp_path / filename).write_bytes(b"{}")
    entry = {"filename": filename, "format": "json", "bytes": 2}
    with pytest.raises(LicenseHistoryError, match="export_incomplete"):
        OperatorHistoryFiles.validate([entry, entry], tmp_path, ["json", "yaml"])


def test_export_file_can_exceed_the_json_handoff_bound(tmp_path: Path) -> None:
    """The handoff byte limit must not reject a complete large export."""
    filename = "mist_org_license_history_20261217T000000Z_12345678.json"
    size = (tmp_path / filename).write_text(" " * (16 * 1024 * 1024) + "{}", encoding="utf-8")
    entries = [{"filename": filename, "format": "json", "bytes": size}]
    assert size > 16 * 1024 * 1024
    assert OperatorHistoryFiles.validate(entries, tmp_path, ["json"]) == entries
