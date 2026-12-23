"""Reserve a destination name across worker restarts without storing configuration or credentials."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from src.mist.access.auth.operator.worker.campus.staging.inventory.generation.journal import BuildJournal
from src.mist.access.auth.operator.worker.campus.staging.schema import (
    ProfileAction,
    SiteReview,
    SwitchReview,
    SwitchScope,
)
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
        self.builds = BuildJournal(self._storage, self._operator)

    def _keys(self, request: SwitchScope) -> tuple[str, str]:
        """An organization template can conflict across sites, MSP grants, or operators."""
        source, destination = request.source, request.destination
        target = [destination.org_id, request.name.casefold()]
        if request.family != "switch":  # Keep existing switch and gateway reservations intact.
            target.append(request.family)
        owner = [self._operator, request.msp, source.org_id, source.site_id, destination.site_id]
        resource = hashlib.sha256(json.dumps(target).encode()).hexdigest()
        return resource, hashlib.sha256(json.dumps(owner).encode()).hexdigest()

    def require_free(self, request: SwitchScope) -> None:
        """Refuse a fresh review for a name with an unresolved or completed submission."""
        resource, _ = self._keys(request)
        record = self._storage.execute(
            "SELECT status FROM attempts WHERE resource = ? AND status IN ('unknown','created')", (resource,)
        )
        if record is not None:
            raise ReservedTemplate("Check the destination for a previous or uncertain creation before another review.")

    def begin(self, *reviews: SwitchReview | SiteReview | ProfileAction) -> tuple[str, ...]:
        """Record every confirmed action before a failed check or interruption can hide it."""
        attempts = tuple(str(uuid4()) for _ in reviews)
        LOGGER.info("Recording %d confirmed campus actions.", len(reviews))
        with self._storage.transaction() as database:
            for index, (review, attempt) in enumerate(zip(reviews, attempts, strict=True)):
                resource, owner = self._keys(review.request)
                database.execute(
                    "INSERT INTO attempts VALUES (?, ?, ?, 'blocked', ?)",
                    (attempt, resource, owner, datetime.now(UTC).isoformat()),
                )
                database.execute(
                    "INSERT INTO review_evidence VALUES (?, ?, ?)",
                    (attempt, hashlib.sha256(review.body.encode()).hexdigest(), int(index > 0)),
                )
        LOGGER.debug("Recorded %d confirmed campus actions.", len(attempts))
        return attempts

    def activate(self, attempt: str) -> None:
        """Distinguish a gateway preflight failure from a gateway that never started."""
        saved = self._storage.execute(
            "UPDATE review_evidence SET deferred = 0 WHERE attempt = ? AND deferred = 1 RETURNING attempt",
            (attempt,),
        )
        if saved != attempt:
            raise ValueError("Cannot verify the deferred campus action.")

    def reserve(self, review: SwitchReview | SiteReview | ProfileAction, attempt: str) -> None:
        """Persist uncertainty first so an interruption cannot permit an automatic retry."""
        request = review.request
        resource, owner = self._keys(request)
        LOGGER.info("Reserving one %s submission.", request.family)
        fingerprint = hashlib.sha256(review.body.encode()).hexdigest()
        saved = self._storage.execute(
            "UPDATE attempts SET status = 'unknown', changed = ? "
            "WHERE attempt = ? AND resource = ? AND owner = ? AND status = 'blocked' "
            "AND attempt IN (SELECT attempt FROM review_evidence WHERE deferred = 0 AND fingerprint = ?) "
            "RETURNING attempt",
            (datetime.now(UTC).isoformat(), attempt, resource, owner, fingerprint),
        )
        if saved != attempt:
            raise ValueError("Cannot verify the template reservation.")
        LOGGER.debug("Recorded one %s reservation.", request.family)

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
        """Never let a competing blocked action hide an active reservation for this operator."""
        status = self._storage.execute(
            "SELECT CASE WHEN status = 'blocked' AND deferred = 1 THEN 'skipped' ELSE status END "
            "FROM attempts LEFT JOIN review_evidence USING(attempt) WHERE resource = ? AND owner = ? "
            "ORDER BY status IN ('unknown','created') DESC, attempts.rowid DESC LIMIT 1",
            self._keys(request),
        )
        if status not in (None, "unknown", "created", "failed", "blocked", "skipped"):
            raise ValueError("Invalid template history.")
        return status

    def fingerprint(self, request: SwitchScope) -> str | None:
        """Older reservations lack a fingerprint and must remain uncertain."""
        return self._storage.execute(
            "SELECT fingerprint FROM attempts JOIN review_evidence USING(attempt) "
            "WHERE resource = ? AND owner = ? AND status = 'unknown'",
            self._keys(request),
        )
