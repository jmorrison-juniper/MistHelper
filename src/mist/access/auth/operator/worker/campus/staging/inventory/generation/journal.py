"""Reserve the lab site across workers until a build has a verified result."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from uuid import uuid4

from src.mist.access.auth.operator.worker.campus.staging.schema import SwitchScope
from src.mist.access.auth.operator.worker.campus.staging.storage import ResultStorage

LOGGER = logging.getLogger(__name__)


class BuildJournal:
    """Keep build outcomes separate from creation history and never retain configuration."""

    def __init__(self, storage: ResultStorage, operator: str) -> None:
        """Use the same private storage and permissions as other decisions."""
        self._storage = storage
        self._operator = operator

    def _keys(self, request: SwitchScope) -> tuple[str, str]:
        """Reserve the complete lab site, but authorize result reads for one operator and decision scope."""
        target = [request.destination.org_id, request.destination.site_id]
        source = [request.msp, request.source.org_id, request.source.site_id]
        owner = [self._operator, *source, *target, request.name.casefold()]
        return (
            hashlib.sha256(json.dumps(target).encode()).hexdigest(),
            hashlib.sha256(json.dumps(owner).encode()).hexdigest(),
        )

    def check(self, request: SwitchScope, *, lookup: bool = False) -> str | None:
        """Do not permit a new name or a different operator to bypass an uncertain submission."""
        site, owner = self._keys(request)
        if lookup:
            return self._storage.execute(
                "SELECT status FROM evpn_builds WHERE owner = ? ORDER BY rowid DESC LIMIT 1", (owner,)
            )
        if self._storage.execute("SELECT attempt FROM evpn_builds WHERE site = ? AND status = 'unknown'", (site,)):
            raise ValueError("Check the uncertain build before another submission.")
        return None

    def reserve(self, request: SwitchScope) -> str:
        """Verify the durable unknown entry on a second connection before sending anything."""
        attempt = str(uuid4())
        keys = (attempt, *self._keys(request))
        LOGGER.info("Reserving the lab site for EVPN generation.")
        self._storage.execute(
            "INSERT INTO evpn_builds VALUES (?, ?, ?, 'unknown', ?)",
            (*keys, datetime.now(UTC).isoformat()),
        )
        query = "SELECT status FROM evpn_builds WHERE attempt = ? AND site = ? AND owner = ?"
        if self._storage.execute(query, keys) != "unknown":
            raise ValueError("Cannot verify the EVPN reservation.")
        LOGGER.debug("Verified one EVPN generation reservation.")
        return attempt

    def finish(self, attempt: str, status: str) -> str:
        """Release the reservation only after a verified result or a definite rejection."""
        if status not in ("generated", "different", "failed", "blocked"):
            raise ValueError("Unverified EVPN generation result.")
        LOGGER.info("Recording the EVPN generation result.")
        saved = self._storage.execute(
            "UPDATE evpn_builds SET status = ?, changed = ? WHERE attempt = ? AND status = 'unknown' RETURNING status",
            (status, datetime.now(UTC).isoformat(), attempt),
        )
        if saved != status:
            raise ValueError("Cannot verify the EVPN generation result.")
        LOGGER.debug("Recorded EVPN generation status %s.", status)
        return status
