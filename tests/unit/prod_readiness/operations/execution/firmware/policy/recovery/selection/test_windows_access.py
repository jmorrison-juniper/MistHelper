"""Prove SID-based Windows ownership and private access decisions on every test platform."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
from src.operations.execution.firmware_policy.sdk import PolicyError


@pytest.fixture
def acl_document() -> dict[str, Any]:
    """Model the current owner and only privileged Windows trustees."""
    return {
        "owner": "S-1-5-21-1-2-3-1001",
        "current": "S-1-5-21-1-2-3-1001",
        "null_dacl": False,
        "rules": [
            {"sid": "S-1-5-21-1-2-3-1001", "allowed": True, "rights": 2032127},
            {"sid": "S-1-5-18", "allowed": True, "rights": 2032127},
            {"sid": "S-1-5-32-544", "allowed": True, "rights": 2032127},
        ],
    }


@pytest.mark.skipif(os.name != "nt", reason="The Windows ACL reader reads only Windows security descriptors.")
def test_windows_reader_accepts_a_private_file_and_refuses_another_account(tmp_path: Path) -> None:
    """Read the real owner and access entries: the owner passes, and a granted local user is refused."""
    path = tmp_path / "private.json"
    path.write_text("{}", encoding="utf-8")
    BackupAccess.windows(path)  # The owner-only inherited ACL is the private baseline.
    subprocess.run(["icacls", str(path), "/grant", "*S-1-5-32-545:(R)"], capture_output=True, check=True)
    with pytest.raises(PolicyError, match="another account"):  # A granted Users entry must stop the decision.
        BackupAccess.windows(path)


@pytest.mark.skipif(os.name != "nt", reason="The Windows ACL reader reads only Windows security descriptors.")
def test_windows_reader_refuses_a_missing_file_without_disclosing_its_path(tmp_path: Path) -> None:
    """A failed security read must refuse without echoing the private path."""
    path = tmp_path / "missing-private-backup.json"
    with pytest.raises(PolicyError) as error:
        BackupAccess.windows(path)
    assert "missing-private-backup" not in str(error.value)


@pytest.mark.parametrize(
    "case", ["owner", "everyone", "users", "null", "missing", "sid", "rights", "allowed", "unknown"]
)
def test_windows_owner_and_access_rejections(
    tmp_path: Path, monkeypatch: Any, acl_document: dict[str, Any], case: str
) -> None:
    """Reject broad access, wrong ownership, missing ACLs, and unparseable rule evidence."""
    if case == "owner":
        acl_document["owner"] = "S-1-5-21-1-2-3-1002"
    elif case in ("everyone", "users"):
        sid = "S-1-1-0" if case == "everyone" else "S-1-5-32-545"
        acl_document["rules"].append({"sid": sid, "allowed": True, "rights": 1})
    elif case == "null":
        acl_document["null_dacl"] = True
    elif case == "missing":
        acl_document["rules"] = []
    elif case == "sid":
        acl_document["current"] = "owner-name"
    else:
        acl_document["rules"][0][case] = "invalid"
    monkeypatch.setattr(BackupAccess, "windows_document", lambda path: acl_document)
    with pytest.raises(PolicyError):
        BackupAccess.windows(tmp_path)


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("attributes", [0, stat.FILE_ATTRIBUTE_REPARSE_POINT, None])
def test_windows_private_file_branch_requires_the_acl_query(
    tmp_path: Path, monkeypatch: Any, directory: bool, attributes: int | None
) -> None:
    """Reject junctions, reparse files, and missing Windows evidence before ACL lookup."""
    path = tmp_path / "private.json"
    path.mkdir() if directory else path.write_text("{}")
    original = path.lstat()
    status = SimpleNamespace(st_mode=original.st_mode, st_nlink=original.st_nlink)
    if attributes is not None:
        status.st_file_attributes = attributes
    calls: list[Path] = []
    monkeypatch.setattr(BackupAccess, "windows", lambda value: calls.append(value))
    with monkeypatch.context() as context:
        context.setattr("src.operations.execution.firmware_policy.recovery.backup.sys.platform", "win32")
        context.delattr("src.operations.execution.firmware_policy.recovery.backup.os.getuid", raising=False)
        if attributes == 0:
            BackupAccess.verify(path, directory=directory, status=status)
        else:
            with pytest.raises(PolicyError, match="without reparse points"):
                BackupAccess.verify(path, directory=directory, status=status)
    assert calls == ([path] if attributes == 0 else [])


@pytest.mark.parametrize("platform", ["linux", "darwin"])
@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("access", [(1001, 0o700), (1002, 0o700), (1001, 0o750), (1001, 0o704)])
def test_posix_private_access_requires_current_owner_and_private_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str, directory: bool, access: tuple[int, int]
) -> None:
    """Keep POSIX owner and access checks independent of the Windows ACL query."""
    owner, mode = access
    path = tmp_path / "private.json"
    status = SimpleNamespace(st_mode=(stat.S_IFDIR if directory else stat.S_IFREG) | mode, st_nlink=1, st_uid=owner)
    calls: list[Path] = []
    monkeypatch.setattr(BackupAccess, "windows", lambda value: calls.append(value))
    with monkeypatch.context() as context:
        context.setattr("src.operations.execution.firmware_policy.recovery.backup.sys.platform", platform)
        context.setattr(
            "src.operations.execution.firmware_policy.recovery.backup.os.getuid", lambda: 1001, raising=False
        )
        if owner == 1001 and mode == 0o700:
            BackupAccess.verify(path, directory=directory, status=status)
        else:
            with pytest.raises(PolicyError, match="different account or permits access"):
                BackupAccess.verify(path, directory=directory, status=status)
    assert calls == []
