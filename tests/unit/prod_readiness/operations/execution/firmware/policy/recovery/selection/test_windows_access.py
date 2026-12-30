"""Prove SID-based Windows ownership and private access decisions on every test platform."""

from __future__ import annotations

import ctypes
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess, WindowsAclReader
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


def test_windows_document_reads_only_the_bound_handle_and_closes_it(
    tmp_path: Path, monkeypatch: Any, acl_document: dict[str, Any]
) -> None:
    """The ACL read must use the descriptor from the no-follow open, and release it afterwards."""
    path = tmp_path / "a'; Write-Output unwanted;'.json"  # A hostile-looking name that never enters a command
    path.write_text("{}", encoding="utf-8")  # Create a real file so the descriptor is valid
    seen: list[int] = []

    def read(descriptor: int) -> dict[str, Any]:
        """Record the descriptor that the reader received and return the trusted document."""
        seen.append(descriptor)  # Keep the handle number for the close check
        return acl_document

    monkeypatch.setattr(WindowsAclReader, "read_descriptor", read)
    assert BackupAccess.windows_document(path) == acl_document  # The reader result is returned unchanged
    assert len(seen) == 1  # Exactly one handle is read
    with pytest.raises(OSError):
        os.fstat(seen[0])  # The descriptor is closed after the read


def test_windows_owner_rights_rule_is_accepted_only_for_verified_owner(
    tmp_path: Path, monkeypatch: Any, acl_document: dict[str, Any]
) -> None:
    """Accept the default OWNER RIGHTS (S-1-3-4) rule once the owner check has passed."""
    acl_document["rules"].append({"sid": "S-1-3-4", "allowed": True, "rights": 2032127})
    monkeypatch.setattr(BackupAccess, "windows_document", lambda path: acl_document)
    assert BackupAccess.windows(tmp_path) is None  # Accepted without raising, so the rule is allowed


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


@pytest.mark.parametrize("failure", ["open", "read"])
def test_windows_acl_unavailable_or_invalid_report_fails(tmp_path: Path, monkeypatch: Any, failure: str) -> None:
    """No platform failure can become permission success or disclose diagnostic text."""
    path = tmp_path / "backup.json"  # The checked name whose descriptor cannot be read
    path.write_text("{}", encoding="utf-8")  # Create a real file so the failure comes from the read path

    def open_failure(target: Path) -> int:
        """Simulate an unavailable handle without a real platform failure."""
        raise OSError("private-fixture")

    def read_failure(descriptor: int) -> dict[str, Any]:
        """Simulate a failed in-process security descriptor read."""
        raise OSError("private-fixture")

    if failure == "open":
        monkeypatch.setattr(BackupAccess, "open_no_follow", open_failure)
    else:
        monkeypatch.setattr(
            "src.operations.execution.firmware_policy.recovery.backup.WindowsAclReader.read_descriptor",
            read_failure,
        )
    with pytest.raises(PolicyError) as error:
        BackupAccess.windows_document(path)
    assert "private-fixture" not in str(error.value)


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
    monkeypatch.setattr(BackupAccess, "windows", lambda value, descriptor=None: calls.append(value))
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
    monkeypatch.setattr(BackupAccess, "windows", lambda value, descriptor=None: calls.append(value))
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


class FakeWindowsFunction:
    """Accept the argument and return type declarations that the Windows library pair makes."""

    def __init__(self) -> None:
        """Start without declared argument types or a declared return type."""
        self.argtypes: Any = None  # Argument types that the library pair declared
        self.restype: Any = None  # Return type that the library pair declared


class FakeWindowsLibrary:
    """Return the same function object for each name, as a real library object does."""

    def __init__(self, name: str) -> None:
        """Remember the library name and start with no function objects."""
        self.name = name  # Library name for the construction record
        self.functions: dict[str, FakeWindowsFunction] = {}  # Function objects created on first use

    def __getattr__(self, function_name: str) -> FakeWindowsFunction:
        """Create a function object on first use and return that same object afterwards."""
        return self.functions.setdefault(function_name, FakeWindowsFunction())  # Keep one object per name


def test_windows_libraries_are_constructed_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated Windows checks must reuse one kernel32 object and one advapi32 object."""
    constructed: list[str] = []  # Library names in the order that they were constructed

    def fake_library(name: str, use_last_error: bool = False) -> FakeWindowsLibrary:
        """Record each construction and return a fake library with the requested name."""
        constructed.append(name)  # Count every construction so a repeat is visible
        return FakeWindowsLibrary(name)

    monkeypatch.setattr(WindowsAclReader.Libraries, "_instance", None)  # Start from an empty process cache
    monkeypatch.setattr(ctypes, "WinDLL", fake_library, raising=False)  # Replace the loader on every platform
    with monkeypatch.context() as context:
        # Simulate the Windows branch on any test host
        context.setattr("src.operations.execution.firmware_policy.recovery.backup.sys.platform", "win32")
        first = WindowsAclReader.Libraries.load()  # The first check loads both libraries
        second = WindowsAclReader.Libraries.load()  # Later checks reuse the same pair
    assert first is second  # One pair serves every check in the process
    assert constructed == ["kernel32", "advapi32"]  # Each library loads exactly once
    assert first.kernel.CreateFileW.restype is ctypes.c_void_p  # The declared prototype stays on the cached object


def test_windows_libraries_refuse_other_platforms_without_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-Windows process must refuse the Windows pair before any library loads."""
    constructed: list[str] = []  # Any construction attempt would appear here
    monkeypatch.setattr(WindowsAclReader.Libraries, "_instance", None)  # Start from an empty process cache
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **options: constructed.append(name), raising=False)
    with monkeypatch.context() as context:
        # Simulate the non-Windows branch so the refusal path runs
        context.setattr("src.operations.execution.firmware_policy.recovery.backup.sys.platform", "linux")
        with pytest.raises(PolicyError):
            WindowsAclReader.Libraries.load()  # The refusal happens before any Windows library loads
    assert constructed == []  # No Windows library was constructed
    assert WindowsAclReader.Libraries._instance is None  # The process cache stays empty
