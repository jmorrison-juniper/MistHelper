"""Hold a read-only draft plan without claiming that its evidence is verified."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal

LOGGER = logging.getLogger(__name__)


class DraftPlanError(ValueError):
    """Report an invalid draft without including its contents."""


@dataclass(frozen=True)
class DraftPlan:
    """Bind JSON documents without checking for secrets or authorizing destination writes."""

    selection: bytes = field(repr=False)
    evidence: bytes = field(repr=False)
    mappings: bytes = field(repr=False)
    actions: bytes = field(repr=False)
    fingerprint: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Normalize the documents and bind every byte to the draft fingerprint."""
        LOGGER.info("Normalizing the campus clone draft plan")
        for name in ("selection", "evidence", "mappings", "actions"):
            normalized = self._normalize(getattr(self, name), name == "selection")
            object.__setattr__(self, name, normalized)
        LOGGER.debug("Normalized four campus clone draft documents")
        LOGGER.info("Calculating the campus clone draft fingerprint")
        digest = hashlib.sha256(b"campus-clone-draft-v1")
        for document in (self.selection, self.evidence, self.mappings, self.actions):
            digest.update(len(document).to_bytes(8, "big"))
            digest.update(document)
        object.__setattr__(self, "fingerprint", digest.hexdigest())
        LOGGER.debug("Calculated the campus clone draft fingerprint")

    @staticmethod
    def _normalize(document: bytes, selection: bool) -> bytes:
        """Accept JSON objects or arrays of objects without duplicate keys."""
        if not isinstance(document, bytes):
            LOGGER.error("Campus clone draft document is not JSON bytes")
            raise DraftPlanError("Each draft document must be JSON bytes")
        normalized = None
        try:
            # Decimal avoids rounding before the encoder rejects unsupported fractional values.
            data = json.loads(document, object_pairs_hook=DraftPlan._unique_object, parse_float=Decimal)
            valid = (
                isinstance(data, dict)
                if selection
                else isinstance(data, list) and all(isinstance(item, dict) for item in data)
            )
            if valid:
                normalized = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
        except (UnicodeError, ValueError, TypeError, RecursionError):
            normalized = None
        if normalized is None:
            LOGGER.error("Campus clone draft document has invalid JSON or an invalid shape")
            raise DraftPlanError("A draft document has invalid JSON or an invalid shape")
        return normalized

    @staticmethod
    def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        """Reject duplicate keys so that every reader sees the same document."""
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    @property
    def reviewable(self) -> bool:
        """Reject review because the draft does not validate its inputs."""
        return False

    @property
    def write_authorized(self) -> bool:
        """Reject writes because this draft contains no verified approval."""
        return False
