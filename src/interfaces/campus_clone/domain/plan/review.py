"""Bind a synthetic inventory to a scoped rehearsal. No record grants Mist access."""

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from src.interfaces.campus_clone.domain.addressing.address import AddressBlock, AddressOverlapValidator
from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping
from src.interfaces.campus_clone.domain.plan import DraftPlan
from src.interfaces.campus_clone.domain.plan.action import Action, Fields, Kind, Result, Status
from src.interfaces.campus_clone.domain.selection import CloneSelection, SelectionRules, SelectionValidator, SiteScope

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, repr=False)
class Observation:
    """Record synthetic source and lab observations separately from live evidence."""

    source: SiteScope
    destination: SiteScope
    observed_at: datetime
    fingerprint: str
    occupied: tuple[str, ...]

    def __post_init__(self) -> None:
        """Require a UTC instant and explicit inventory for collision detection."""
        if not isinstance(self.observed_at, datetime) or self.observed_at.utcoffset() != timedelta(0):
            raise ValueError("A rehearsal observation requires UTC")
        SelectionRules.validate_scope("source", self.source)
        SelectionRules.validate_scope("destination", self.destination)
        SelectionRules.require_distinct_scopes(self.source, self.destination)
        Fields.digest(self.fingerprint)
        Fields.keys(self.occupied)


class PlanRules:
    """Validate all dependencies before the operator can confirm the rehearsal."""

    @staticmethod
    def check(plan: Plan) -> None:
        """Bind evidence to the exact sites and require immutable inputs."""
        Fields.key(plan.msp)
        selected = SelectionValidator(tuple(Kind), ("switch", "gateway", "ap")).validate(plan.selection)
        if selected != plan.selection or not isinstance(plan.evidence, Observation):
            raise ValueError("A rehearsal requires an immutable selection and synthetic evidence")
        if selected.source != plan.evidence.source or selected.destination != plan.evidence.destination:
            raise ValueError("The observation does not match the selected sites")
        PlanRules.addresses(plan.mappings)
        PlanRules.graph(selected, plan.actions)

    @staticmethod
    def addresses(mappings: tuple[AddressMapping, ...]) -> None:
        """Check the whole batch because an exclusion on one row cannot protect another row."""
        if not isinstance(mappings, tuple) or len(mappings) > 1_000:
            raise ValueError("Invalid rehearsal mappings")
        if not all(isinstance(item, AddressMapping) for item in mappings):
            raise ValueError("Invalid rehearsal mapping")
        blocks = [
            AddressBlock(cidr, item.collision_domain) for item in mappings for cidr in (item.source, item.destination)
        ]
        AddressOverlapValidator().require_disjoint(blocks)

    @staticmethod
    def graph(selection: CloneSelection, actions: tuple[Action, ...]) -> None:
        """Require prerequisites before consumers to exclude cycles and forward references."""
        if not isinstance(actions, tuple) or not 1 <= len(actions) <= 2_000:
            raise ValueError("Invalid rehearsal action list")
        seen: set[str] = set()
        for action in actions:
            if not isinstance(action, Action) or action.scope != selection.destination:
                raise ValueError("An action must target the selected destination")
            key = Fields.key(action.key)
            if key in seen or not Fields.keys(action.dependencies).issubset(seen):
                raise ValueError("Duplicate action or unresolved prerequisite")
            seen.add(key)
        if {item.kind.value for item in actions} != set(selection.components):
            raise ValueError("Review each required component and its dependencies")

    @staticmethod
    def fingerprint(plan: Plan) -> str:
        """Include all input fields and the MSP in a separate rehearsal namespace."""
        scope = {"rehearsal_msp": plan.msp, **asdict(plan.selection)}
        evidence = {**asdict(plan.evidence), "observed_at": plan.evidence.observed_at.isoformat()}
        return DraftPlan(
            json.dumps(scope).encode(),
            json.dumps([evidence]).encode(),
            json.dumps([asdict(item) for item in plan.mappings]).encode(),
            json.dumps([asdict(item) for item in plan.actions]).encode(),
        ).fingerprint


@dataclass(frozen=True, slots=True, repr=False)
class Plan:
    """Identify the exact proposed simulation, not a verified live clone."""

    msp: str
    selection: CloneSelection
    evidence: Observation
    mappings: tuple[AddressMapping, ...]
    actions: tuple[Action, ...]
    fingerprint: str = field(init=False)

    def __post_init__(self) -> None:
        """Reject a partial graph before calculating the review fingerprint."""
        LOGGER.info("Checking the campus rehearsal plan")
        PlanRules.check(self)
        object.__setattr__(self, "fingerprint", PlanRules.fingerprint(self))
        LOGGER.debug("Checked %d rehearsal actions", len(self.actions))

    def preflight(self) -> tuple[Result, ...]:
        """Report existing targets and all affected dependents before confirmation."""
        LOGGER.info("Checking the simulated destination inventory")
        occupied = Fields.keys(self.evidence.occupied)
        blocked: set[str] = set()
        results: list[Result] = []
        for action in self.actions:
            key = Fields.key(action.key)
            status = Status.PLANNED
            if key in occupied:
                status = Status.BLOCKED
            elif blocked.intersection(Fields.keys(action.dependencies)):
                status = Status.SKIPPED
            if status != Status.PLANNED:
                blocked.add(key)
            results.append(Result(action, status))
        LOGGER.debug("Found %d unavailable rehearsal actions", len(blocked))
        return tuple(results)

    @property
    def write_authorized(self) -> bool:
        """A synthetic observation cannot satisfy the live evidence contract."""
        return False
