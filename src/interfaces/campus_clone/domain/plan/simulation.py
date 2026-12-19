"""Exercise create-only decisions against one in-memory destination, never a Mist session."""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from threading import Lock

from src.interfaces.campus_clone.domain.plan.action import Action, Fields, Result, Status
from src.interfaces.campus_clone.domain.plan.approval import Approval, Review
from src.interfaces.campus_clone.domain.plan.review import Observation, Plan

LOGGER = logging.getLogger(__name__)


class Lab:
    """Keep the conflict check and the simulated creation in one critical section."""

    def __init__(self, evidence: Observation, failures: Mapping[str, Status] | None = None) -> None:
        """Bind the simulation to one observation and explicit failure scenarios."""
        if not isinstance(evidence, Observation):
            raise ValueError("The simulator requires a synthetic inventory")
        self._evidence = evidence
        self._occupied = set(Fields.keys(evidence.occupied))
        self._created: set[str] = set()
        self._lock = Lock()
        self._failures: dict[str, Status] = {}
        for key, status in (failures or {}).items():
            if not isinstance(status, Status) or status not in (Status.FAILED, Status.UNKNOWN):
                raise ValueError("Invalid simulated failure")
            self._failures[Fields.key(key)] = status

    @property
    def created(self) -> frozenset[str]:
        """Exclude preexisting resources and unresolved outcomes from the success count."""
        with self._lock:
            return frozenset(self._created)

    def reserve(self, key: str) -> None:
        """Model a concurrent allocation without replacing any resource."""
        with self._lock:
            self._occupied.add(Fields.key(key))

    def run(self, review: Review, approval: Approval, current: Plan) -> tuple[Result, ...]:
        """Consume the approval once and return a decision for every reviewed action."""
        lifetime = review.consume(approval, current)
        if current.evidence != self._evidence:
            raise ValueError("The simulated inventory changed. Start a new review.")
        LOGGER.info("Starting the campus rehearsal with %d actions", len(current.actions))
        results: list[Result] = []
        completed: set[str] = set()
        for index, action in enumerate(current.actions, 1):
            LOGGER.info("Checking campus rehearsal action %d", index)
            result = self._attempt(action, completed, lifetime)
            results.append(result)
            LOGGER.debug("Campus rehearsal action %d: %s", index, result.status.value)
        LOGGER.debug("Completed %d rehearsal decisions", len(results))
        return tuple(results)

    def _attempt(self, action: Action, completed: set[str], lifetime: timedelta) -> Result:
        """Require this run's prerequisites and reserve uncertain keys against retries."""
        if not Fields.keys(action.dependencies).issubset(completed):
            return Result(action, Status.SKIPPED)
        key = Fields.key(action.key)
        with self._lock:
            age = datetime.now(UTC) - self._evidence.observed_at
            if not timedelta(0) <= age < lifetime:
                return Result(action, Status.BLOCKED, expired=True)
            if key in self._occupied:
                return Result(action, Status.BLOCKED)
            status = self._failures.get(key, Status.CREATED)
            if status != Status.FAILED:
                self._occupied.add(key)  # An uncertain creation may already own this name.
            if status == Status.CREATED:
                self._created.add(key)
                completed.add(key)  # Another run's creation never satisfies this dependency.
            return Result(action, status)
