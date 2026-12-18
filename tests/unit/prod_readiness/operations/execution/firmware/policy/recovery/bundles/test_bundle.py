"""Reject hostile legacy bundles and preserve original private files."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import PolicyBackup
from src.operations.execution.firmware_policy.recovery.bundle import BundleFiles
from src.operations.execution.firmware_policy.sdk import PolicyError
from tests.unit.prod_readiness.operations.execution.firmware.policy.recovery.fakes import RestoreSession


def test_valid_bundle_is_private_unchanged_and_sanitized(tmp_path: Path) -> None:
    """Expose scope metadata while keeping private values in the original file."""
    session = RestoreSession(tmp_path)
    original = session.path.read_bytes()
    bundle = BundleFiles(session.backup).read(session.path.stem)
    assert bundle.records == session.saved
    assert "private-fixture" not in json.dumps(bundle.summary())
    assert session.path.read_bytes() == original
    if os.name != "nt":
        assert session.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("content", [b"", b"{}", b"[]", b"bad json", b'{"records":[],"records":[]}'])
def test_invalid_json_and_envelopes_fail(tmp_path: Path, content: bytes) -> None:
    """Unreadable or ambiguous input cannot enter a restoration plan."""
    session = RestoreSession(tmp_path)
    session.path.write_bytes(content)
    with pytest.raises(PolicyError):
        BundleFiles(session.backup).read(session.path.stem)
    assert session.writes == []


@pytest.mark.parametrize("change", ["checksum", "count", "empty", "duplicate", "scope", "identifier", "time", "nan"])
def test_tampered_envelopes_fail(tmp_path: Path, change: str) -> None:
    """Reject bad identity and shape even when an attacker recalculates the checksum."""
    session = RestoreSession(tmp_path)
    document = json.loads(session.path.read_text())
    if change == "checksum":
        document["sha256"] = "0" * 64
    elif change == "count":
        document["record_count"] = True
    elif change == "time":
        document["created_at"] = "2026-10-14T10:00:00"
    else:
        mutations: dict[str, Any] = {
            "empty": [],
            "duplicate": [document["records"][0]] * 2,
            "scope": [{"scope": "device", "id": session.saved[0]["id"], "settings": {}}],
            "identifier": [{"scope": "org", "id": "../../token", "settings": {}}],
            "nan": [{"scope": "org", "id": session.saved[0]["id"], "settings": {"allow_mist": float("nan")}}],
        }
        document["records"] = mutations[change]
        document["record_count"] = len(document["records"])
        document["sha256"] = "invalid" if change == "nan" else PolicyBackup.digest(document["records"])
    session.path.write_text(json.dumps(document))
    with pytest.raises(PolicyError):
        BundleFiles(session.backup).read(session.path.stem)
    assert session.writes == []


def test_symlink_hardlink_traversal_and_public_files_fail(tmp_path: Path) -> None:
    """The loader must reject unsafe file identity before reading settings."""
    session = RestoreSession(tmp_path)
    files = BundleFiles(session.backup)
    with pytest.raises(PolicyError):
        files.read("../outside")
    linked = session.path.with_name("11111111-1111-4111-8111-111111111111.json")
    os.link(session.path, linked)
    with pytest.raises(PolicyError):
        files.read(session.path.stem)
    linked.unlink()
    if os.name != "nt":
        session.path.chmod(0o640)
        with pytest.raises(PolicyError):
            files.read(session.path.stem)


def _can_create_symlink(directory: Path) -> bool:
    """Probe whether this account may create a symbolic link without changing host privileges."""
    probe = directory / "symlink-probe"  # A throwaway name in the test directory
    try:
        probe.symlink_to(directory)  # Attempt the same link type that the safety test needs
    except OSError:
        return False  # Windows without the symlink privilege or Developer Mode refuses here
    probe.unlink()  # Remove the probe link
    return True


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="This platform has no symbolic link support")
def test_symlink_to_validated_bundle_fails(tmp_path: Path) -> None:
    """A symbolic link at a bundle name must be refused before its target is read."""
    if not _can_create_symlink(tmp_path):
        pytest.skip("This Windows account lacks the symlink privilege; the junction test covers the reparse path.")
    session = RestoreSession(tmp_path)  # Saved backup that the link would redirect to
    files = BundleFiles(session.backup)  # Loader under test
    linked = session.path.with_name("11111111-1111-4111-8111-111111111111.json")  # Checked name that becomes a link
    linked.symlink_to(session.path)  # Redirect the checked name to the real backup
    with pytest.raises(PolicyError):
        files.read(linked.stem)  # Refuse the link instead of following it


def test_oversized_record_fails(tmp_path: Path) -> None:
    """A per-record bound must not become an aggregate bundle size threshold."""
    session = RestoreSession(tmp_path)
    session.path.write_bytes(b'{"records":[{"settings":{"large":"' + b"x" * (8 * 1024 * 1024 + 1) + b'"}}]}')
    with pytest.raises(PolicyError, match="record resource limit"):
        BundleFiles(session.backup).read(session.path.stem)


def test_duplicate_setting_keys_are_rejected_before_checksum_validation(tmp_path: Path) -> None:
    """Ambiguous record values cannot disappear during the streamed object decode."""
    session = RestoreSession(tmp_path)
    text = session.path.read_text()
    text = text.replace('"allow_mist": true', '"allow_mist": true, "allow_mist": false', 1)
    session.path.write_text(text)
    with pytest.raises(PolicyError, match="duplicate JSON keys"):
        BundleFiles(session.backup).read(session.path.stem)
    assert session.writes == []


def test_truncated_late_record_cannot_become_a_partial_bundle(tmp_path: Path) -> None:
    """A valid first record cannot bypass a missing late record delimiter."""
    session = RestoreSession(tmp_path)
    text = session.path.read_text()
    session.path.write_text(text[: text.index('"site_id"') + 15])
    with pytest.raises(PolicyError):
        BundleFiles(session.backup).read(session.path.stem)
    assert session.writes == []


def test_job_status_directory_is_not_a_backup_selection(tmp_path: Path) -> None:
    """Private portal status can share the private root without entering restoration."""
    session = RestoreSession(tmp_path)
    (session.backup.root / ".portal-jobs").mkdir(mode=0o700)
    assert [row["token"] for row in BundleFiles(session.backup).list()] == [session.path.stem]


def test_restored_mtime_same_size_edit_fails_the_next_write_check(tmp_path: Path) -> None:
    """A same-size edit with a restored modification time must still fail the per-write identity check."""
    session = RestoreSession(tmp_path)  # Saved backup with a known same-size value "8.8.8.8"
    files = BundleFiles(session.backup)
    bundle = files.read(session.path.stem)  # Capture the handle-based identity after validation
    files.unchanged(bundle)  # An unchanged source passes the write check
    original = session.path.stat()  # Keep the modification time to restore after the edit
    text = session.path.read_text(encoding="utf-8")  # Read the complete private backup text
    session.path.write_text(text.replace('"8.8.8.8"', '"8.8.8.9"'), encoding="utf-8")  # Same-size edit
    os.utime(session.path, ns=(original.st_atime_ns, original.st_mtime_ns))  # Hide the edit in modification time
    with pytest.raises(PolicyError):
        files.unchanged(bundle)  # Change time from the handle must reveal the edit
