"""Require an exact confirmation on one current, server-owned rehearsal review."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from src.interfaces.campus_clone.domain.plan.action import Fields, Status
from src.interfaces.campus_clone.domain.plan.review import Plan
from src.interfaces.campus_clone.domain.selection import SelectionRules, SiteScope


@dataclass(frozen=True, slots=True, repr=False)
class Approval:
    """Describe the reviewed context without providing a transferable execution token."""

    operator: str
    destination: SiteScope
    plan_fingerprint: str
    confirmation: str

    def __post_init__(self) -> None:
        """Reject invalid confirmation text before a review can retain it."""
        if not isinstance(self.confirmation, str) or self.confirmation != "CONFIRM":
            raise ValueError("Type CONFIRM exactly as shown")
        SelectionRules.require_token("operator", self.operator)
        SelectionRules.validate_scope("destination", self.destination)
        Fields.digest(self.plan_fingerprint)


class Review:
    """Serialize confirmation and consumption in the process that owns this rehearsal."""

    def __init__(self, plan: Plan, lifetime: timedelta) -> None:
        """Refuse conflicts or stale evidence before asking for confirmation."""
        if not isinstance(plan, Plan) or not isinstance(lifetime, timedelta) or lifetime <= timedelta(0):
            raise ValueError("Invalid rehearsal plan or lifetime")
        if any(result.status != Status.PLANNED for result in plan.preflight()):
            raise ValueError("Resolve the destination conflict before review")
        self._plan = plan
        self._lifetime = lifetime
        self._lock = Lock()
        self._approval: Approval | None = None
        self._closed = False
        self._require_current()

    def _require_current(self) -> None:
        """Check freshness at review, confirmation, and consumption."""
        age = datetime.now(UTC) - self._plan.evidence.observed_at
        if not timedelta(0) <= age < self._lifetime:
            self._closed = True
            raise ValueError("The observation is not current. Start a new review.")

    def confirm(self, answer: object) -> Approval:
        """Accept the original text once without case conversion or whitespace removal."""
        with self._lock:
            if self._closed or self._approval is not None:
                raise ValueError("This review cannot issue another approval")
            self._require_current()
            if not isinstance(answer, str) or answer != "CONFIRM":
                self._closed = True
                raise ValueError("Type CONFIRM exactly as shown")
            selected = self._plan.selection
            self._approval = Approval(selected.operator, selected.destination, self._plan.fingerprint, answer)
            return self._approval

    def consume(self, approval: Approval, current: Plan) -> timedelta:
        """Consume one attempt and return the lifetime relative to the original observation."""
        with self._lock:
            if self._closed or self._approval is None:
                raise ValueError("No active rehearsal approval")
            self._closed = True
            self._require_current()
            if approval is not self._approval or not isinstance(current, Plan) or current != self._plan:
                raise ValueError("The approval does not match this review")
            return self._lifetime
