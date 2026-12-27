"""Prove complete settings backups verify and private data cannot reach portal outputs."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BACKUP_DIRECTORY, PolicyBackup
from src.operations.execution.firmware_policy.sdk import PolicyError
from tests.unit.prod_readiness.operations.execution.firmware.policy.fakes import ORG_ID, SITE_ID
from web_portal.services.data_browser import DataBrowserService
from web_portal.services.output_scan import OutputFileScanner


def former_chunked_digest(records: list[dict[str, Any]]) -> str:
    """Hash records with the former per-chunk encoder that the stored checksums were written with."""
    digest = hashlib.sha256(b"[")  # Start the canonical list exactly as the former encoder did
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)  # Same options as production
    for index, record in enumerate(records):  # Visit each record in its stored order
        if index:  # Separate each pair of records with a comma
            digest.update(b",")
        for chunk in encoder.iterencode(record):  # Feed the pure Python encoder chunks to the hash
            digest.update(chunk.encode("utf-8"))
    digest.update(b"]")  # Close the canonical list
    return digest.hexdigest()  # Return the hexadecimal form that production returns


PAYLOAD_RECORD: dict[str, Any] = {
    "scope": "site",
    "id": SITE_ID,
    "settings": {"ssr": {"conductor_token": "x" * 121856}},
}  # Large fake settings value, sized like the scale test payload


@pytest.mark.parametrize(
    "records",
    [
        [],
        [{"scope": "org", "id": ORG_ID, "settings": {"ssr": {"conductor_token": "private-fixture"}}}],
        [{"nested": {"b": [1, 2.5, None, True, False], "a": {"text": "caf\u00e9 \u2603 \U0001f600"}}}],
        [PAYLOAD_RECORD],
    ],
)
def test_digest_keeps_the_former_chunked_bytes(records: list[dict[str, Any]]) -> None:
    """Stored checksums stay valid when the digest encodes each record with one call."""
    assert PolicyBackup.digest(records) == former_chunked_digest(records)


@pytest.mark.parametrize("left, right", [(True, 1), (1, 1.0), (0.0, -0.0)])
def test_digest_still_separates_values_that_python_equality_merges(left: Any, right: Any) -> None:
    """Checksums keep type-sensitive equality for values that Python treats as equal."""
    assert left == right  # Python equality merges these two values
    left_digest = PolicyBackup.digest([{"value": left}])  # Checksum of the first value
    right_digest = PolicyBackup.digest([{"value": right}])  # Checksum of the second value
    assert left_digest != right_digest  # The checksum separates values that Python equality merges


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
    scanner = OutputFileScanner(str(tmp_path))
    scanner.snapshot()
    path = PolicyBackup(tmp_path).save(
        [{"scope": "org", "id": ORG_ID, "settings": {"conductor_token": "private-fixture"}}]
    )
    browser = DataBrowserService(str(tmp_path))
    assert browser.list_files() == []
    assert browser.resolve_safe_path(str(path.relative_to(tmp_path))) is None
    assert browser.preview_file(str(path.relative_to(tmp_path)), 1, 50, "") == {"error": "File not found"}
    assert scanner.changed_files() == []
    if os.name != "nt":
        alias = tmp_path / "visible.json"
        alias.symlink_to(path)
        assert browser.resolve_safe_path(alias.name) is None
