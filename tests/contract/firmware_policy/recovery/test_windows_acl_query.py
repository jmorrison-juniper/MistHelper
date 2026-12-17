"""Run the real Windows ACL query so a backup created by the current account passes private access checks."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The Windows ACL query runs only on Windows.")


def test_real_acl_query_reports_current_owner_for_new_backup_file(tmp_path: Path) -> None:
    """Prove the fixed query reads a real file ACL and that the private access check accepts it."""
    backup_file = tmp_path / "backup.json"  # A file that the current account creates
    backup_file.write_text("{}", encoding="utf-8")  # Give the ACL a real object to describe
    document = BackupAccess.windows_document(backup_file)  # Run the fixed PowerShell query for this path
    assert document["owner"] == document["current"]  # The current account owns the new file
    assert document["null_dacl"] is False  # The file has a discretionary ACL, not an unrestricted one
    BackupAccess.windows(backup_file)  # The unchanged private access rules accept the real ACL


def test_real_acl_query_reports_current_owner_for_new_backup_directory(tmp_path: Path) -> None:
    """Prove the same query handles a directory, which the backup root uses."""
    backup_directory = tmp_path / "private"  # A directory that the current account creates
    backup_directory.mkdir()  # Create the real directory before the ACL read
    document = BackupAccess.windows_document(backup_directory)  # Run the fixed PowerShell query for this path
    assert document["owner"] == document["current"]  # The current account owns the new directory
    BackupAccess.windows(backup_directory)  # The unchanged private access rules accept the real ACL
