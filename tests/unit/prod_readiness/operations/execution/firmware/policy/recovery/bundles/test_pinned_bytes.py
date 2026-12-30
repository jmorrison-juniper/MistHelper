"""Prove that one complete parse and later raw reads protect every byte of a private backup."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import (
    BackupAccess,
    BackupProof,
    PolicyBackup,
    PrivateFile,
    WindowsAclReader,
)
from src.operations.execution.firmware_policy.recovery.bundle import BundleFiles, PinnedText
from src.operations.execution.firmware_policy.sdk import PolicyError
from tests.unit.prod_readiness.operations.execution.firmware.policy.fakes import ORG_ID
from tests.unit.prod_readiness.operations.execution.firmware.policy.recovery.fakes import RestoreSession


def damage(path: Path, change: str) -> None:
    """Rewrite one private file in place, so its permissions and its file index stay the same."""
    raw = path.read_bytes()  # Start from the exact bytes that the parse accepted
    variants = {
        "value": raw.replace(b"8.8.8.8", b"8.8.8.9"),  # Same size, different setting
        "space": raw.replace(b'"records": ', b'"records":  '),  # Same records, different bytes
        "added": raw + b" ",  # One more byte that JSON ignores
        "short": raw[:-1],  # One lost byte
    }
    assert variants[change] != raw, f"The damage case changed nothing: {change}"  # Prove that the case is real
    path.write_bytes(variants[change])


def test_parse_pins_the_sha256_of_every_raw_byte(tmp_path: Path) -> None:
    """The pin covers the raw file, also when a character crosses a chunk boundary."""
    session = RestoreSession(tmp_path)
    document = json.loads(session.path.read_text(encoding="utf-8"))  # Reuse the valid envelope of the fixture
    document["records"][0]["settings"]["note"] = "x" + "\u2603" * 100_000  # Three bytes for each character
    document["sha256"] = PolicyBackup.digest(document["records"])  # Keep the canonical checksum correct
    session.path.write_bytes(json.dumps(document, ensure_ascii=False).encode("utf-8"))  # Store raw UTF-8 text
    bundle = BundleFiles(session.backup).read(session.path.stem)
    assert bundle.records == document["records"]  # Each split character survives the chunked decode
    assert bundle.raw == hashlib.sha256(session.path.read_bytes()).hexdigest()  # The pin covers the complete file


def test_a_part_of_one_character_is_not_the_end_of_the_file() -> None:
    """The parser reads an empty string as the end, so a split character must not produce one."""
    text = PinnedText(io.BytesIO("\u2603}".encode()))  # Four raw bytes, two characters
    assert [text.read(1), text.read(1), text.read(1)] == ["\u2603", "}", ""]  # Only the real end is empty
    assert text.digest.hexdigest() == hashlib.sha256("\u2603}".encode()).hexdigest()  # Every byte is pinned


def test_a_truncated_character_is_refused() -> None:
    """A file that ends inside one character has no complete text."""
    text = PinnedText(io.BytesIO("\u2603".encode()[:2]))  # Two of the three bytes
    with pytest.raises(UnicodeDecodeError):
        text.read(65536)


@pytest.mark.parametrize("change", ["value", "space", "added", "short"])
def test_raw_reads_refuse_each_changed_byte_even_with_an_equal_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A changed byte fails by content alone, for the source file and for the recovery file."""
    session = RestoreSession(tmp_path)
    files = BundleFiles(session.backup)
    monkeypatch.setattr(BackupAccess, "identity", lambda status: (0,))  # Hide every size and time change
    bundle = files.read(session.path.stem)
    pin = session.backup.verify(session.path, session.saved)
    files.reread(bundle)  # The unchanged source passes
    assert session.backup.reread(pin) == (0,)  # The unchanged recovery file passes and returns its identity
    damage(session.path, change)
    with pytest.raises(PolicyError, match="source backup changed"):
        files.reread(bundle)
    with pytest.raises(PolicyError, match="does not match the original settings"):
        session.backup.reread(pin)


def test_a_replaced_source_file_with_equal_bytes_ends_the_plan(tmp_path: Path) -> None:
    """Equal bytes in another file are not the file that the preview selected."""
    session = RestoreSession(tmp_path)
    files = BundleFiles(session.backup)
    bundle = files.read(session.path.stem)
    copy = session.path.with_name("copy.tmp")  # The replacement gets its own file index
    shutil.copy2(session.path, copy)  # Keep the bytes, the times, and the private mode
    os.replace(copy, session.path)  # Swap the file below the selected name
    with pytest.raises(PolicyError, match="source backup changed"):
        files.reread(bundle)


@pytest.mark.parametrize("target", ["missing", "outside"])
def test_a_pin_without_its_private_file_is_refused(tmp_path: Path, target: str) -> None:
    """A lost file or a file in another directory cannot prove a recovery."""
    session = RestoreSession(tmp_path)
    bundle = BundleFiles(session.backup).read(session.path.stem)
    pin = session.backup.verify(session.path, session.saved)
    if target == "missing":
        session.path.unlink()  # The durable file is gone after the parse
        with pytest.raises(PolicyError, match="could not be read or parsed"):
            BundleFiles(session.backup).reread(bundle)
        with pytest.raises(PolicyError, match="could not be verified"):
            session.backup.reread(pin)
    else:
        with pytest.raises(PolicyError, match="outside the private backup directory"):
            PolicyBackup(tmp_path / "other").reread(pin)  # Another data folder does not own this file


def test_proof_refuses_records_that_change_type_in_memory(tmp_path: Path) -> None:
    """Python treats True and 1 as equal, so only the canonical digest can refuse this change."""
    records = [{"scope": "org", "id": ORG_ID, "settings": {"allow_mist": True}}]
    backup = PolicyBackup(tmp_path)
    proof = BackupProof(backup.save(records), records, "plan")
    records[0]["settings"] = {"allow_mist": 1}  # Equal in Python, different in JSON
    assert proof.records == [{"scope": "org", "id": ORG_ID, "settings": {"allow_mist": True}}]  # The first check passes
    with pytest.raises(PolicyError, match="does not match the original settings"):
        proof.verify(backup, records, "plan")
    assert proof.consumed is False  # A refused proof never permits a write


def test_a_change_during_a_read_refuses_the_result(tmp_path: Path) -> None:
    """A reader cannot use content from a file that another writer changed meanwhile."""
    session = RestoreSession(tmp_path)
    with pytest.raises(PolicyError, match="changed while it was read"):
        with PrivateFile.reading(session.backup.root, session.path) as source:
            source.stream.read()  # The reader has every byte
            damage(session.path, "added")  # The file grows before the final identity check


def test_a_refused_access_check_closes_the_handle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file that fails the access check must not leave an open handle."""
    session = RestoreSession(tmp_path)
    handles: list[int] = []  # Each handle that reached the access check

    def refuse(path: Path, status: Any, descriptor: int) -> None:
        """Record the open handle, then refuse its owner or its access rules."""
        os.fstat(descriptor)  # The handle is still open here
        handles.append(descriptor)
        raise PolicyError("The backup belongs to a different account.")

    monkeypatch.setattr(BackupAccess, "verify", refuse)
    with pytest.raises(PolicyError, match="different account"):
        PrivateFile.open(session.path)
    assert len(handles) == 1  # One open reached the check
    with pytest.raises(OSError):
        os.fstat(handles[0])  # The refused handle is closed


def test_a_wrong_type_is_refused_before_any_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A directory or a device at the checked name must not be opened."""
    opened: list[Path] = []  # Any open attempt would appear here
    monkeypatch.setattr(BackupAccess, "open_no_follow", lambda path: opened.append(path))
    with pytest.raises(PolicyError, match="private regular file with one link"):
        PrivateFile.open(tmp_path)  # The test directory is not a regular file
    assert opened == []


def test_windows_reads_the_access_list_and_the_identity_from_one_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two separate opens leave a gap for a swap, so the Windows branch must use one handle."""
    session = RestoreSession(tmp_path)
    account = "S-1-5-21-1-2-3-1001"  # The owner, who is also the current account
    document = {"owner": account, "current": account, "null_dacl": False}
    document["rules"] = [{"sid": account, "allowed": True, "rights": 2032127}]  # Only the owner has access
    opened: list[int] = []  # Each handle that the check opened
    listed: list[int] = []  # Each handle whose access list was read
    original = {name: getattr(os, name) for name in ("fstat", "lstat")}  # Real status readers of this host

    def windows_status(name: str) -> Any:
        """Add the Windows attribute field to the status values of this host."""
        fields = ("st_mode", "st_nlink", "st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")

        def read(target: Any) -> SimpleNamespace:
            """Return the real values with the attributes of a normal file."""
            status = original[name](target)
            return SimpleNamespace(**{field: getattr(status, field) for field in fields}, st_file_attributes=0)

        return read

    def open_once(path: Path) -> int:
        """Record one open of the checked name."""
        opened.append(os.open(path, os.O_RDONLY))
        return opened[-1]

    expected = BackupAccess.identity(session.path.lstat())
    with monkeypatch.context() as context:  # Limit the simulated platform to one production call
        context.setattr("src.operations.execution.firmware_policy.recovery.backup.sys.platform", "win32")
        context.setattr(BackupAccess, "open_windows_reparse_point", open_once)
        context.setattr(WindowsAclReader, "read_descriptor", lambda handle: listed.append(handle) or document)
        for name in original:
            context.setattr(os, name, windows_status(name))
        identity = PrivateFile.identity(session.path)
    assert identity == expected  # The values belong to the checked file
    assert len(opened) == 1 and listed == opened  # The access list came from the one open handle
