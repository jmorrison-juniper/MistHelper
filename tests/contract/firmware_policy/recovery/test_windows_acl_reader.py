"""Prove the in-process Windows ACL reader reports the same owner, account, and rules as the former PowerShell query."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
from src.operations.execution.firmware_policy.recovery.windows_acl import WindowsAclReader

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="The Windows ACL reader runs only on Windows.")

# Test-only oracle. Production no longer starts PowerShell; this query only proves that the reader matches it.
ORACLE_QUERY = """
$ErrorActionPreference = 'Stop'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$path = $env:MISTHELPER_BACKUP_ACL_PATH
if ([System.IO.Directory]::Exists($path)) {
    $acl = [System.IO.Directory]::GetAccessControl($path)
} else {
    $acl = [System.IO.File]::GetAccessControl($path)
}
$raw = [System.Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(), 0)
$rules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]) |
    ForEach-Object { @{sid=$_.IdentityReference.Value;
        allowed=($_.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow);
        rights=[int64]$_.FileSystemRights} })
@{owner=$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;
  current=$identity; null_dacl=($null -eq $raw.DiscretionaryAcl); rules=$rules} |
    ConvertTo-Json -Depth 4 -Compress
"""


def oracle_document(path: Path) -> dict[str, Any]:
    """Run the test-only PowerShell oracle for one path and return its parsed report."""
    root = Path(os.environ["SystemRoot"])  # Use the Windows system directory for Windows PowerShell 5.1
    environment = {**os.environ, "MISTHELPER_BACKUP_ACL_PATH": str(path)}  # Pass the path as a literal value
    result = subprocess.run(  # Test-only child process that never runs in production
        [
            str(root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            ORACLE_QUERY,
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(result.stdout)  # Parse the report the production code used to read


def rule_set(document: dict[str, Any]) -> set[tuple[str, bool, int]]:
    """Compare rules as a set, because the two readers may order equal ACEs differently."""
    return {(rule["sid"], rule["allowed"], int(rule["rights"])) for rule in document["rules"]}


@pytest.mark.parametrize("kind", ["file", "directory"])
def test_in_process_reader_matches_the_former_powershell_report(tmp_path: Path, kind: str) -> None:
    """Match owner, account, null-DACL state, and every rule of a new file or directory."""
    target = tmp_path / ("private" if kind == "directory" else "backup.json")  # A real object created by this account
    if kind == "directory":
        target.mkdir()  # Create the backup root shape
    else:
        target.write_text("{}", encoding="utf-8")  # Create the backup file shape
    expected = oracle_document(target)  # Former PowerShell report for the same object
    descriptor = BackupAccess.open_no_follow(target)  # Bind to the same object as production
    try:
        actual = WindowsAclReader.read_descriptor(descriptor)  # In-process report from that handle
    finally:
        os.close(descriptor)  # Release the handle after the read
    assert actual["owner"] == expected["owner"]  # Same owner SID
    assert actual["current"] == expected["current"]  # Same current account SID
    assert actual["null_dacl"] is expected["null_dacl"]  # Same null-DACL state
    assert rule_set(actual) == rule_set(expected)  # Same trustees, allow or deny, and rights
