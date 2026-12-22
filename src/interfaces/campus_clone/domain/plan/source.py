"""Bind a selected address map to the source observations without storing raw settings."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True, repr=False)
class RouterEvidence:
    """Keep both gateway IDs in the order used for the private read."""

    first: str
    second: str
    fingerprint: str

    def __post_init__(self) -> None:
        """Refuse duplicate or noncanonical IDs before the worker requests device settings."""
        for identifier in (self.first, self.second):
            if not isinstance(identifier, str) or str(UUID(identifier)) != identifier:
                raise ValueError("Invalid selected gateway ID.")
        if self.first == self.second:
            raise ValueError("Select two distinct gateways.")
        SourceEvidence.validate(self.fingerprint)


@dataclass(frozen=True, slots=True, repr=False)
class SourceEvidence:
    """Require every source projection used by a selected template review."""

    devices: str
    networks: str
    fabric_plan: str
    router_plan: RouterEvidence | None

    def __post_init__(self) -> None:
        """Reject partial evidence rather than omitting one comparison."""
        for digest in (self.devices, self.networks, self.fabric_plan):
            self.validate(digest)
        if self.router_plan is not None and not isinstance(self.router_plan, RouterEvidence):
            raise ValueError("Invalid selected gateway evidence.")

    @staticmethod
    def validate(value: object) -> None:
        """Require a complete digest, not a prefix or a truth value."""
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("Invalid source evidence.")

    @staticmethod
    def fingerprint(reply: dict[str, object]) -> str:
        """Ignore object key order but preserve list order and the exact JSON types."""
        if reply.get("ok") is not True:
            raise ValueError("The source read failed.")
        canonical = json.dumps(reply, sort_keys=True, allow_nan=False)
        return hashlib.sha256(canonical.encode("ascii")).hexdigest()

    @classmethod
    def parse(cls, value: object) -> SourceEvidence | None:
        """Only a direct template review can omit the comparison by sending null."""
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) != {"devices", "networks", "fabric_plan", "router_plan"}:
            raise ValueError("Invalid source comparison fields.")
        pair = value["router_plan"]
        if pair is not None:
            if not isinstance(pair, dict) or set(pair) != {"first", "second", "fingerprint"}:
                raise ValueError("Invalid source gateway fields.")
            pair = RouterEvidence(**pair)
        return cls(value["devices"], value["networks"], value["fabric_plan"], pair)
