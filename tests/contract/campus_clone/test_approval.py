"""Exercise approval only against a synthetic campus inventory."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingProvenance
from src.interfaces.campus_clone.domain.plan.action import Action, Kind, Status
from src.interfaces.campus_clone.domain.plan.approval import Approval, Review
from src.interfaces.campus_clone.domain.plan.review import Observation, Plan
from src.interfaces.campus_clone.domain.selection import CloneSelection, SiteScope


@pytest.fixture
def plan() -> Plan:
    """Bind a lab to a different organization and a complete synthetic observation."""
    source = SiteScope("production", "site-a")
    destination = SiteScope("lab", "site-b")
    selection = CloneSelection("operator", source, destination, ("networks",), ("switch",))
    actions = (Action(destination, Kind.NETWORK, "network", (), "a" * 64),)
    evidence = Observation(source, destination, datetime.now(UTC), "b" * 64, ())
    return Plan("msp", selection, evidence, (), actions)


class TestRehearsalApproval:
    """Refuse invalid or stale reviews without an opportunity to replay the old approval."""

    @pytest.mark.parametrize("answer", ["", "confirm", " CONFIRM", "CONFIRM ", "CONFIRM\n", "CONFIRM\x00", None])
    def test_rejects_inexact_confirmation(self, plan: Plan, answer: object) -> None:
        """Never trim whitespace or convert a non-string to text."""
        review = Review(plan, timedelta(minutes=1))
        with pytest.raises(ValueError, match="CONFIRM"):
            review.confirm(answer)

    @pytest.mark.parametrize("change", ["operator", "destination", "plan_fingerprint"])
    def test_rejects_another_approval(self, plan: Plan, change: str) -> None:
        """Reject an approval with another operator, lab, or fingerprint."""
        review = Review(plan, timedelta(minutes=1))
        approval = review.confirm("CONFIRM")
        values = {"operator": "other", "destination": plan.selection.source, "plan_fingerprint": "c" * 64}
        forged = replace(approval, **{change: values[change]})
        with pytest.raises(ValueError, match="approval"):
            review.consume(forged, plan)
        with pytest.raises(ValueError, match="approval"):
            review.consume(approval, plan)

    def test_rejects_changed_input(self, plan: Plan) -> None:
        """Every changed input requires a new review, even after valid confirmation."""
        for changed in (
            replace(plan, msp="other"),
            replace(plan, selection=replace(plan.selection, devices=("another",))),
            replace(plan, evidence=replace(plan.evidence, fingerprint="c" * 64)),
            replace(plan, actions=(replace(plan.actions[0], fingerprint="d" * 64),)),
        ):
            review = Review(plan, timedelta(minutes=1))
            approval = review.confirm("CONFIRM")
            assert changed.fingerprint != plan.fingerprint
            with pytest.raises(ValueError, match="approval"):
                review.consume(approval, changed)

    def test_only_one_caller_can_claim(self, plan: Plan) -> None:
        """Simultaneous requests cannot both start the same rehearsal."""
        review = Review(plan, timedelta(minutes=1))
        approval = review.confirm("CONFIRM")
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(review.consume, approval, plan) for _ in range(2)]
        assert sorted(type(attempt.exception()).__name__ for attempt in attempts) == ["NoneType", "ValueError"]
        with pytest.raises(ValueError, match="approval"):
            review.confirm("CONFIRM")

    def test_mapping_changes_invalidate_review(self, plan: Plan) -> None:
        """Do not let the same confirmation move a network to another free prefix."""
        provenance = MappingProvenance("192.0.2.0/24", (), "lab")
        mapping = AddressMapping("10.1.0.0/25", "192.0.2.0/25", "routing", provenance)
        original = replace(plan, mappings=(mapping,))
        review = Review(original, timedelta(minutes=1))
        changed = replace(plan, mappings=(replace(mapping, destination="192.0.2.128/25"),))
        assert original.fingerprint != changed.fingerprint
        with pytest.raises(ValueError, match="approval"):
            review.consume(review.confirm("CONFIRM"), changed)
        with pytest.raises(ValueError, match="overlap"):
            replace(plan, mappings=(mapping, replace(mapping, source="10.1.0.128/25")))

    def test_cannot_supply_an_approval_before_confirmation(self, plan: Plan) -> None:
        """Knowing the fingerprint cannot substitute for a confirmation on this review."""
        review = Review(plan, timedelta(minutes=1))
        approval = Approval("operator", plan.selection.destination, plan.fingerprint, "CONFIRM")
        with pytest.raises(ValueError, match="approval"):
            review.consume(approval, plan)
        assert plan.write_authorized is False
        assert "production" not in repr(plan)
        assert plan.fingerprint not in repr(approval)


@pytest.mark.parametrize("seconds", [-61, 60])
def test_observation_outside_the_review_window(plan: Plan, seconds: int) -> None:
    """Refuse old observations and observations from the future."""
    observed = plan.evidence.observed_at + timedelta(seconds=seconds)
    changed = replace(plan, evidence=replace(plan.evidence, observed_at=observed))
    with pytest.raises(ValueError, match="current"):
        Review(changed, timedelta(minutes=1))


def test_graph_must_have_one_destination_and_resolved_dependencies(plan: Plan) -> None:
    """A different site, cycle, unresolved prerequisite, or duplicate must stop review."""
    action = plan.actions[0]
    for actions in (
        (replace(action, scope=plan.selection.source),),
        (replace(action, dependencies=("network",)),),
        (replace(action, dependencies=("missing",)),),
        (action, replace(action, key="NETWORK")),
        (),
    ):
        with pytest.raises(ValueError):
            replace(plan, actions=actions)
    conflict = replace(plan, evidence=replace(plan.evidence, occupied=("NETWORK",)))
    assert conflict.preflight()[0].status is Status.BLOCKED
    with pytest.raises(ValueError, match="conflict"):
        Review(conflict, timedelta(minutes=1))
