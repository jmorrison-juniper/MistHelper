"""Keep selected-MSP discovery and a single switch review inside one operator worker."""

__lazy_modules__ = (  # Keep optional campus discovery and creation outside the shared login deadline.
    "src.mist.access.auth.operator.worker.campus.composition",
    "src.mist.access.auth.operator.worker.campus.schema",
    "src.mist.access.auth.operator.worker.campus.staging",
    "src.mist.access.auth.operator.worker.campus.staging.commands",
)

import logging
from pathlib import Path
from typing import TypeGuard

from mistapi import APISession

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.sessions.session_store import EXPORT_DIRECTORY_NAME
from src.mist.access.auth.operator.worker.campus.composition import CampusReads
from src.mist.access.auth.operator.worker.campus.schema import CampusRequest
from src.mist.access.auth.operator.worker.campus.staging import SwitchStaging
from src.mist.access.auth.operator.worker.campus.staging.commands import SwitchCommand, SwitchCommands

LOGGER = logging.getLogger(__name__)


class CampusChannel:
    """Bind a pending review to the verified SDK process, never to a browser-supplied identity."""

    def __init__(self, directory: Path | None) -> None:
        """Retain the application-selected export directory across the private worker login."""
        self._directory = directory
        self._commands: SwitchCommands | None = None

    @staticmethod
    def deadline(message: dict[str, object]) -> float | None:
        """Use the same finite command table at each boundary of the worker pipe."""
        try:
            if message.get("op") == "campus":
                CampusRequest.parse(message)
                return 120.0
            if message.get("op") == "campus_switch":
                SwitchCommand.parse(message)
                return 240.0
        except (TypeError, ValueError):
            LOGGER.error("Rejected a malformed campus command before dispatch.")
        return None

    def run(
        self, session: APISession, identity: OperatorIdentity | None, message: dict[str, object]
    ) -> dict[str, object]:
        """Use only the private login, including for read-only result recovery."""
        if identity is None or identity.msp_operator is not True:
            return {"ok": False, "reason": "not_authenticated"}
        if self.deadline(message) is None:
            return {"ok": False, "reason": "command_not_allowed"}
        if message["op"] == "campus":
            return CampusReads(session, identity).run(message)
        directory = self._directory
        if not self._trusted(directory):
            LOGGER.error("The private campus storage directory is unavailable.")
            return {"ok": False, "reason": "switch_unavailable"}
        if self._commands is None:
            self._commands = SwitchCommands(SwitchStaging(session, identity, directory.parent.parent))
        return self._commands.run(message)

    @staticmethod
    def _trusted(directory: Path | None) -> TypeGuard[Path]:
        """Never derive a database location from a relative, missing, or redirected session folder."""
        return (
            directory is not None
            and directory.is_absolute()
            and directory.parent.name == EXPORT_DIRECTORY_NAME
            and directory.is_dir()
            and directory.resolve() == directory
        )

    def close(self) -> None:
        """Discard pending worker evidence when the session ends."""
        if self._commands is not None:
            self._commands.close()
        self._directory = None
