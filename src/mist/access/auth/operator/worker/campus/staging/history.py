"""Reserve a destination name across worker restarts without storing configuration or credentials."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from src.mist.access.auth.operator.worker.campus.staging.schema import SwitchRequest, SwitchScope
from src.mist.access.auth.operator.worker.campus.staging.storage import ResultStorage

LOGGER = logging.getLogger(__name__)


class ReservedTemplate(ValueError):
    """Distinguish a prior submission from a newly detected inventory conflict."""


class SwitchHistory:
    """Separate the organization-wide collision key from the private operator and site key."""

    def __init__(self, data: Path, operator: str) -> None:
        """Bind every result to the account from the private worker login."""
        self._storage = ResultStorage(data)
        self._operator = operator.lower()

    def _keys(self, request: SwitchScope) -> tuple[str, str]:
        """An organization template can conflict across sites, MSP grants, or operators."""
        source, destination = request.source, request.destination
        target = [destination.org_id, request.name.casefold()]
        if request.family == "gateway":  # Keep the original switch keys so an upgrade cannot release a reservation.
            target.append("gateway")
        owner = [self._operator, request.msp, source.org_id, source.site_id, destination.site_id]
        resource = hashlib.sha256(json.dumps(target).encode()).hexdigest()
        return resource, hashlib.sha256(json.dumps(owner).encode()).hexdigest()

    def require_free(self, request: SwitchRequest) -> None:
        """Refuse a fresh review for a name with an unresolved or completed submission."""
        resource, _ = self._keys(request)
        record = self._storage.execute(
            "SELECT status FROM attempts WHERE resource = ? AND status IN ('unknown','created')", (resource,)
        )
        if record is not None:
            raise ReservedTemplate("Check the destination for a previous or uncertain creation before another review.")

    def reserve(self, request: SwitchRequest) -> str:
        """Persist uncertainty first so an interruption cannot permit an automatic retry."""
        resource, owner = self._keys(request)
        attempt = str(uuid4())
        LOGGER.info("Reserving one %s template submission.", request.family)
        self._storage.execute(
            "INSERT INTO attempts VALUES (?, ?, ?, 'unknown', ?)",
            (attempt, resource, owner, datetime.now(UTC).isoformat()),
        )
        if self.result(request) != "unknown":
            raise ValueError("Cannot verify the template reservation.")
        LOGGER.debug("Verified one %s template reservation.", request.family)
        return attempt

    def finish(self, attempt: str, status: str) -> None:
        """Keep an uncertain record unless the worker verifies a final result."""
        if status not in ("created", "failed", "blocked"):
            raise ValueError("Invalid final template result.")
        saved = self._storage.execute(
            "UPDATE attempts SET status = ?, changed = ? WHERE attempt = ? AND status = 'unknown' RETURNING status",
            (status, datetime.now(UTC).isoformat(), attempt),
        )
        if saved != status:
            raise ValueError("Cannot verify the final template result.")

    def result(self, request: SwitchScope) -> str | None:
        """Return only the latest status for this operator and this exact site pair."""
        status = self._storage.execute(
            "SELECT status FROM attempts WHERE resource = ? AND owner = ? ORDER BY rowid DESC LIMIT 1",
            self._keys(request),
        )
        if status not in (None, "unknown", "created", "failed", "blocked"):
            raise ValueError("Invalid template history.")
        return status
