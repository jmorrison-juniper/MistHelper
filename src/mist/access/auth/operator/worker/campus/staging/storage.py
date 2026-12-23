"""Keep the submission record outside temporary login folders and public reports."""

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from src.mist.access.auth.operator.sessions.session_store import EXPORT_DIRECTORY_NAME
from src.operations.execution.firmware_policy.recovery.backup import BackupAccess

LOGGER = logging.getLogger(__name__)


class ResultStorage:
    """Commit each state change separately so no database lock spans an SDK call."""

    def __init__(self, data: Path) -> None:
        """Use only a trusted worker data root, never an operator-supplied filename."""
        self._root = data.resolve() / EXPORT_DIRECTORY_NAME
        self._folder = self._root / ".campus"
        self._path = self._folder / "results.sqlite3"

    def verify(self) -> None:
        """Reject links and shared files before SQLite can open the result database."""
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self._root.is_symlink() or self._root.is_junction():
            raise ValueError("The operator storage root cannot be a link.")
        self._folder.mkdir(mode=0o700, exist_ok=True)
        BackupAccess.verify(self._folder, directory=True)
        try:
            self._path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            LOGGER.debug("Checking the existing campus result database.")
        BackupAccess.verify(self._path)

    @staticmethod
    def _initialize(connection: sqlite3.Connection) -> None:
        """Release only a definite rejection or an expiry before submission."""
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS evpn_builds (attempt TEXT PRIMARY KEY NOT NULL, "
            "site TEXT NOT NULL, owner TEXT NOT NULL, status TEXT NOT NULL "
            "CHECK(status IN ('unknown','generated','different','failed','blocked')), changed TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS pending_build ON evpn_builds(site) WHERE status = 'unknown'"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS attempts ("
            "attempt TEXT PRIMARY KEY NOT NULL, resource TEXT NOT NULL, owner TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK(status IN ('unknown','created','failed','blocked')), changed TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS reserved_template ON attempts(resource) "
            "WHERE status IN ('unknown','created')"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS review_evidence ("
            "attempt TEXT PRIMARY KEY NOT NULL REFERENCES attempts(attempt), "
            "fingerprint TEXT NOT NULL, deferred INTEGER NOT NULL CHECK(deferred IN (0,1)))"
        )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit a complete approval or neither action if a local write fails."""
        LOGGER.info("Checking the private campus result store.")
        self.verify()
        with closing(sqlite3.connect(self._path.as_uri() + "?mode=rw", uri=True, timeout=2)) as database:
            database.execute("PRAGMA foreign_keys = ON")
            self._initialize(database)
            with database:
                yield database
        LOGGER.debug("Completed the private campus result transaction.")

    def execute(self, statement: str, values: tuple[str, ...]) -> str | None:
        """Use a fresh private connection for each commit and independent read."""
        with self.transaction() as database:
            row = database.execute(statement, values).fetchone()
        LOGGER.debug("Completed the campus result operation. Record present: %s.", row is not None)
        return None if row is None else str(row[0])
