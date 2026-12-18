"""Bind each private backup descriptor to the path status that was validated before the open."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
from src.operations.execution.firmware_policy.sdk import PolicyError


def test_open_bound_accepts_the_validated_regular_file(tmp_path: Path) -> None:
    """Open the same regular file that the earlier path status described."""
    backup_file = tmp_path / "backup.json"  # The file that validation accepted
    backup_file.write_text("{}", encoding="utf-8")  # Give the descriptor real content
    descriptor = BackupAccess.open_bound(backup_file, backup_file.lstat())  # Bind to the validated status
    assert descriptor >= 0  # The binding check returns a usable descriptor
    os.close(descriptor)  # Release the handle that the binding check returned


def test_open_bound_rejects_a_name_that_is_not_the_validated_file(tmp_path: Path) -> None:
    """A descriptor for a substituted file must fail the binding check."""
    validated = tmp_path / "validated.json"  # The file that validation accepted
    validated.write_text("{}", encoding="utf-8")  # Create the accepted file
    substituted = tmp_path / "substituted.json"  # The file that now sits at the checked name
    substituted.write_text("{}", encoding="utf-8")  # Create a different file with a different identity
    with pytest.raises(PolicyError, match="changed while it was opened"):
        BackupAccess.open_bound(substituted, validated.lstat())  # The stale status must not bind this file


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "symlink"), reason="POSIX symbolic links")
def test_open_bound_refuses_a_symbolic_link_swapped_in_after_validation(tmp_path: Path) -> None:
    """Refuse to follow a link that replaces a validated regular file."""
    target = tmp_path / "target.json"  # A file outside the validated name
    target.write_text("{}", encoding="utf-8")  # Give the target real content
    link = tmp_path / "backup.json"  # The checked name that becomes a link
    link.symlink_to(target)  # Simulate the substitution after validation
    with pytest.raises(OSError):
        BackupAccess.open_bound(link, target.lstat())  # O_NOFOLLOW must refuse the link


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "mkfifo"), reason="POSIX FIFOs")
def test_open_bound_refuses_a_fifo_without_blocking(tmp_path: Path) -> None:
    """A FIFO at the checked name must fail fast instead of waiting for a writer."""
    fifo = tmp_path / "backup.json"  # The checked name that becomes a FIFO
    os.mkfifo(fifo)  # Create the named pipe
    with pytest.raises(PolicyError, match="private regular file"):
        BackupAccess.open_bound(fifo, fifo.lstat())  # Non-blocking open, then the regular-file check fails


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junctions")
def test_open_bound_refuses_a_windows_junction_swapped_in_after_validation(tmp_path: Path) -> None:
    """A junction at the checked name must be refused as a reparse point, never followed to its target."""
    target = tmp_path / "target"  # A directory that the junction would redirect to
    target.mkdir()  # Create the redirect target
    link = tmp_path / "backup.json"  # The checked name that becomes a junction
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True
    )  # No admin rights needed
    with pytest.raises(PolicyError, match="reparse points"):
        BackupAccess.open_bound(link, link.lstat())  # The reparse attribute on the handle must refuse the open


@pytest.mark.skipif(sys.platform == "win32", reason="The no-follow flag is POSIX-specific")
def test_open_no_follow_fails_closed_when_the_flag_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without O_NOFOLLOW the open must stop, never fall back to an unprotected open."""
    backup_file = tmp_path / "backup.json"  # A regular file that would otherwise open
    backup_file.write_text("{}", encoding="utf-8")  # Give the file content
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)  # Simulate a platform without the flag
    with pytest.raises(PolicyError, match="without following links"):
        BackupAccess.open_no_follow(backup_file)  # The open must refuse instead of following links
