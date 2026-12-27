"""Exclude overlapping policy and restoration writers across local worker processes."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from src.operations.execution.firmware_policy.recovery.backup import BackupAccess
from src.operations.execution.firmware_policy.sdk import PolicyError

from . import WorkerLock


class TargetWrites:
    """Hold every selected organization's native lock through all domain apply safeguards."""

    @staticmethod
    @contextmanager
    def hold(directory: Path, cloud: str, organizations: set[str]) -> Iterator[None]:
        """Refuse another live writer before freshness, mutation, or readback starts."""
        root = directory / ".writer-locks"  # Keep lock ownership under the existing private backup guard.
        root.mkdir(mode=0o700, exist_ok=True)  # Create the private writer-lock folder when absent.
        BackupAccess.verify(root, directory=True)  # Refuse a shared or substituted lock folder.
        with ExitStack() as stack:  # Release each acquired lock on any exit path.
            for identifier in sorted(organizations):  # Sorted order makes the refusal order stable.
                digest = hashlib.sha256(f"{cloud}:{identifier}".encode()).hexdigest()  # Hash the scope.
                path = root / f"{digest}.lock"  # Scope locks never expose cloud or organization identifiers.
                descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)  # Owner only.
                stream: Any = stack.enter_context(os.fdopen(descriptor, "r+b"))  # Close the descriptor on exit.
                BackupAccess.verify(path)  # Reject shared permissions and alternate links.
                WorkerLock.log.info("Request the organization writer lock %s", path.name)  # Trace the request first
                if not WorkerLock.acquire(stream):  # Refuse at once when another writer owns the lock.
                    WorkerLock.log.info("Writer lock %s belongs to another writer", path.name)  # Report the refusal
                    raise PolicyError(  # Refuse with the documented operator text
                        "The selected organization has another active settings writer. "  # First part of the text
                        "Prepare again after it finishes."  # Second part of the text
                    )
                WorkerLock.mark(stream)  # Create the marker only while this writer owns the lock.
                WorkerLock.log.debug("Holding the organization writer lock %s", path.name)  # Confirm the lock is held
            yield  # Domain backup freshness, settings writes, and saved-state checks run while all locks remain held.
