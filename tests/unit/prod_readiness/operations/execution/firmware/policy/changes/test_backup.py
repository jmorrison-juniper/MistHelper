"""Prove complete settings backups verify and private data cannot reach portal outputs."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BACKUP_DIRECTORY, PolicyBackup
from src.operations.execution.firmware_policy.sdk import PolicyError
from tests.unit.prod_readiness.operations.execution.firmware.policy.fakes import ORG_ID, SITE_ID
from web_portal.services.data_browser import DataBrowserService
from web_portal.services.output_scan import OutputFileScanner


def test_full_backup_verifies_content_count_checksum_and_permissions(tmp_path: Path) -> None:
    """Retain complete organization and site settings with private POSIX permissions."""
    records = [
        {"scope": "org", "id": ORG_ID, "settings": {"ssr": {"conductor_token": "private-fixture"}}},
        {"scope": "site", "id": SITE_ID, "settings": {"auto_upgrade": {"enabled": False}, "timezone": "UTC"}},
    ]
    backup = PolicyBackup(tmp_path)
    path = backup.save(records)
    document = json.loads(path.read_text())
    assert document["records"] == records
    assert document["record_count"] == 2
    assert document["sha256"] == backup.digest(records)
    assert "+00:00" in document["created_at"]
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0
        assert path.parent.stat().st_mode & 0o077 == 0
    backup.verify(path, records)


@pytest.mark.parametrize("field", ["records", "record_count", "sha256"])
def test_corrupted_backup_fails_verification(tmp_path: Path, field: str) -> None:
    """Reject changed settings, incomplete counts, and invalid checksums."""
    backup = PolicyBackup(tmp_path)
    records = [{"scope": "org", "id": ORG_ID, "settings": {"timezone": "UTC"}}]
    path = backup.save(records)
    document = json.loads(path.read_text())
    document[field] = None
    path.write_text(json.dumps(document))
    with pytest.raises(PolicyError, match="does not match"):
        backup.verify(path, records)


def test_missing_and_unreadable_backups_fail(tmp_path: Path) -> None:
    """A missing or invalid JSON file cannot satisfy the backup gate."""
    backup = PolicyBackup(tmp_path)
    records = [{"scope": "org", "id": ORG_ID, "settings": {}}]
    path = backup.save(records)
    path.write_text("{incomplete")
    with pytest.raises(PolicyError, match="could not be verified"):
        backup.verify(path, records)
    path.unlink()
    with pytest.raises(PolicyError, match="could not be verified"):
        backup.verify(path, records)


@pytest.mark.parametrize("content", [b"", b"bad json"])
def test_empty_body_and_malformed_json_backup_fail(tmp_path: Path, content: bytes) -> None:
    """Reject empty files and malformed JSON rather than treating them as good backups."""
    backup = PolicyBackup(tmp_path)
    records = [{"scope": "site", "id": SITE_ID, "settings": {"timezone": "UTC"}}]
    path = backup.save(records)
    path.write_bytes(content)
    with pytest.raises(PolicyError, match="could not be verified"):
        backup.verify(path, records)


def test_backup_write_failure_is_explicit(tmp_path: Path) -> None:
    """Refuse an invalid local storage target instead of continuing without a backup."""
    blocked = tmp_path / BACKUP_DIRECTORY
    blocked.write_text("not a directory")
    with pytest.raises(PolicyError, match="could not be written"):
        PolicyBackup(tmp_path).save([{"settings": {}}])


def test_non_json_settings_cannot_be_backed_up(tmp_path: Path) -> None:
    """Reject unreadable complete settings before creating a misleading backup."""
    with pytest.raises(PolicyError, match="cannot be serialized"):
        PolicyBackup(tmp_path).save([{"settings": {"invalid": float("nan")}}])
    assert not (tmp_path / BACKUP_DIRECTORY).exists()


def test_private_backup_is_not_listed_previewed_downloaded_or_scanned(tmp_path: Path) -> None:
    """Deny full settings bundles, including access through another symbolic link."""
    with OutputFileScanner(str(tmp_path)) as scanner:  # Release the scan owner even when the backup raises.
        path = PolicyBackup(tmp_path).save(  # Write the private bundle that the portal must never expose.
            [{"scope": "org", "id": ORG_ID, "settings": {"conductor_token": "private-fixture"}}]  # Fake token only.
        )
        browser = DataBrowserService(str(tmp_path))  # Read the data directory through the portal service.
        assert browser.list_files() == []  # The private bundle must not appear in the listing.
        assert browser.resolve_safe_path(str(path.relative_to(tmp_path))) is None  # Refuse a direct path to it.
        preview = browser.preview_file(str(path.relative_to(tmp_path)), 1, 50, "")  # Request a preview of it.
        assert preview == {"error": "File not found"}  # The portal must not preview the bundle.
        assert scanner.changed_files() == []  # The generic output scan must not report the bundle.
    if os.name != "nt":  # Symbolic links need extra rights on Windows, so run this check on POSIX only.
        alias = tmp_path / "visible.json"  # Name a link that looks like a public file.
        alias.symlink_to(path)  # Point the link at the private bundle.
        assert browser.resolve_safe_path(alias.name) is None  # Refuse access through the link.
