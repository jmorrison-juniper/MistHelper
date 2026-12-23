"""Describe destination-only rehearsal actions without storing configuration bodies."""

import re
from dataclasses import dataclass
from enum import StrEnum

from src.interfaces.campus_clone.domain.selection import SelectionRules, SiteScope


class Kind(StrEnum):
    """Identify the create candidates that the simulator understands."""

    NETWORK = "networks"
    FABRIC = "fabric_topology"
    SWITCH_TEMPLATE = "switch_templates"
    GATEWAY_TEMPLATE = "gateway_templates"
    POLICY = "routing_policies"


class Status(StrEnum):
    """Distinguish an uncertain outcome from a known failure."""

    PLANNED = "planned"
    BLOCKED = "blocked"
    CREATED = "created"
    SKIPPED = "skipped"
    FAILED = "failed"
    UNKNOWN = "unknown"


class Fields:
    """Keep resource keys unambiguous across all simulated resource types."""

    @staticmethod
    def key(value: object) -> str:
        """Return the case-insensitive collision key for a bounded resource label."""
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
            raise ValueError("Invalid rehearsal resource key")
        return value.casefold()

    @classmethod
    def keys(cls, values: tuple[str, ...]) -> frozenset[str]:
        """Reject duplicate references before checking dependency order."""
        if not isinstance(values, tuple) or len(values) > 10_000:
            raise ValueError("Invalid rehearsal resource list")
        keys = frozenset(cls.key(value) for value in values)
        if len(keys) != len(values):
            raise ValueError("Duplicate rehearsal resource key")
        return keys

    @staticmethod
    def digest(value: str) -> None:
        """Require the full fingerprint instead of a display abbreviation."""
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("Invalid rehearsal fingerprint")


@dataclass(frozen=True, slots=True, repr=False)
class Action:
    """Bind a proposed creation to the target, prerequisites, and projected content."""

    scope: SiteScope
    kind: Kind
    key: str
    dependencies: tuple[str, ...]
    fingerprint: str

    def __post_init__(self) -> None:
        """Refuse other operation kinds and malformed dependency lists."""
        SelectionRules.validate_scope("destination", self.scope)
        if not isinstance(self.kind, Kind):
            raise ValueError("Unsupported rehearsal action")
        Fields.key(self.key)
        Fields.keys(self.dependencies)
        Fields.digest(self.fingerprint)


@dataclass(frozen=True, slots=True, repr=False)
class Result:
    """Return a status and fixed guidance without an SDK error or request body."""

    action: Action
    status: Status
    expired: bool = False

    def __post_init__(self) -> None:
        """Reject arbitrary response strings at the report boundary."""
        if not isinstance(self.action, Action) or not isinstance(self.status, Status):
            raise ValueError("Invalid rehearsal result")
        if not isinstance(self.expired, bool) or (self.expired and self.status != Status.BLOCKED):
            raise ValueError("Invalid rehearsal expiry status")

    @property
    def guidance(self) -> str:
        """Explain why a simulated creation stopped and how to continue safely."""
        if self.expired:
            return "The observation is no longer current. Repeat discovery and review."
        return {
            Status.PLANNED: "Review the proposed creation.",
            Status.BLOCKED: "Check the destination for a conflict or an unresolved creation.",
            Status.CREATED: "The simulation created the resource. Mist did not change.",
            Status.SKIPPED: "Resolve the incomplete prerequisite before a new review.",
            Status.FAILED: "Correct the failed creation before a new review.",
            Status.UNKNOWN: "Check the destination. Do not retry an uncertain creation.",
        }[self.status]
