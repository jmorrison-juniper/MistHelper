"""Represent unverified read evidence without storing configuration content.

This record cannot prove inventory completeness or authorize a write. A future
collector must establish those guarantees before complete evidence is supported.
Its digest describes caller-supplied bytes and must be treated as sensitive.
"""

from __future__ import annotations

import hashlib
import logging
import unicodedata
from dataclasses import InitVar, dataclass, field
from datetime import UTC, datetime, timedelta

LOGGER = logging.getLogger(__name__)


class EvidenceError(ValueError):
    """Report invalid evidence without exposing configuration data."""


@dataclass(frozen=True)
class EvidenceScope:
    """Identify an organization and site without holding their configuration."""

    org_id: str
    site_id: str

    def __post_init__(self) -> None:
        """Reject missing identifiers and characters that can change their meaning."""
        for value in (self.org_id, self.site_id):
            if not isinstance(value, str) or not value:
                raise EvidenceError("The scope identifier must be nonempty text")
            if any(char.isspace() or unicodedata.category(char).startswith("C") for char in value):
                raise EvidenceError("The scope identifier must not contain whitespace or control characters")


@dataclass(frozen=True)
class Evidence:
    """Hold an incomplete evidence digest that cannot authorize a destination write."""

    scope: EvidenceScope
    observed_at: datetime
    normalized: InitVar[bytes]
    complete: bool = field(init=False, default=False)
    fingerprint: str = field(init=False, repr=False)

    def __post_init__(self, normalized: bytes) -> None:
        """Validate the record and discard its input after calculating the digest."""
        if not isinstance(self.scope, EvidenceScope):
            raise EvidenceError("The evidence scope is invalid")
        if not isinstance(self.observed_at, datetime) or self.observed_at.utcoffset() != timedelta(0):
            raise EvidenceError("The observation time must use UTC")
        if not isinstance(normalized, bytes):
            raise EvidenceError("The normalized evidence must be bytes")
        object.__setattr__(self, "observed_at", self.observed_at.astimezone(UTC))
        LOGGER.info("Calculating an incomplete evidence fingerprint")
        digest = self._fingerprint(normalized)
        object.__setattr__(self, "fingerprint", digest)
        LOGGER.debug("Calculated an incomplete evidence fingerprint")

    def _fingerprint(self, normalized: bytes) -> str:
        """Bind the normalized content and its context using unambiguous length prefixes."""
        digest = hashlib.sha256()
        values = ("campus-clone-evidence-v1", self.scope.org_id, self.scope.site_id, self.observed_at.isoformat())
        for value in values:
            encoded = value.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
        digest.update(len(normalized).to_bytes(8, "big"))
        digest.update(normalized)
        return digest.hexdigest()
