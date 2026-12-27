"""Verify independent work, dependency stops, and conflict handling without a Mist client."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from src.interfaces.campus_clone.domain.plan.action import Action, Kind, Status
from src.interfaces.campus_clone.domain.plan.approval import Review
from src.interfaces.campus_clone.domain.plan.review import Observation, Plan
from src.interfaces.campus_clone.domain.plan.simulation import Lab
from src.interfaces.campus_clone.domain.selection import CloneSelection, SiteScope


@pytest.fixture
def fabric() -> Plan:
    """Build two independent networks with a template and fabric on only the first network."""
    source = SiteScope("source-org", "source-site")
    destination = SiteScope("lab-org", "lab-site")
    components = ("networks", "switch_templates", "fabric_topology")
    selection = CloneSelection("operator", source, destination, components, ("router-a", "router-b"))
    observation = Observation(source, destination, datetime.now(UTC), "a" * 64, ())
    actions = (
        Action(destination, Kind.NETWORK, "network-a", (), "b" * 64),
        Action(destination, Kind.SWITCH_TEMPLATE, "template", ("network-a",), "c" * 64),
        Action(destination, Kind.FABRIC, "fabric", ("template",), "d" * 64),
        Action(destination, Kind.NETWORK, "network-b", (), "e" * 64),
    )
    return Plan("selected-msp", selection, observation, (), actions)


class TestRehearsal:
    """Exercise the approval and the scoped in-memory destination as one workflow."""

    @pytest.mark.parametrize("failure", [Status.FAILED, Status.UNKNOWN])
    def test_partial_result(self, fabric: Plan, failure: Status, caplog: pytest.LogCaptureFixture) -> None:
        """A failed or uncertain result stops its chain but permits an independent creation."""
        caplog.set_level("DEBUG")
        lab = Lab(fabric.evidence, {"network-a": failure})
        review = Review(fabric, timedelta(minutes=1))
        approval = review.confirm("CONFIRM")
        results = lab.run(review, approval, fabric)
        assert [row.status for row in results] == [failure, Status.SKIPPED, Status.SKIPPED, Status.CREATED]
        assert lab.created == {"network-b"}
        assert "network-a" not in caplog.text
        assert "lab-org" not in caplog.text
        assert "selected-msp" not in caplog.text
        assert fabric.fingerprint not in caplog.text
        with pytest.raises(ValueError, match="approval"):
            lab.run(review, approval, fabric)
        if failure == Status.UNKNOWN:
            assert "Do not retry" in results[0].guidance
            another = Review(fabric, timedelta(minutes=1))
            retry = lab.run(another, another.confirm("CONFIRM"), fabric)
            assert retry[0].status is Status.BLOCKED
            assert retry[-1].status is Status.BLOCKED

    def test_new_conflict_blocks_only_the_affected_chain(self, fabric: Plan) -> None:
        """A resource that appears after review cannot be replaced."""
        occupied = replace(fabric.evidence, occupied=("NETWORK-A",))
        results = replace(fabric, evidence=occupied).preflight()
        assert [row.status for row in results] == [Status.BLOCKED, Status.SKIPPED, Status.SKIPPED, Status.PLANNED]
        lab = Lab(fabric.evidence)
        review = Review(fabric, timedelta(minutes=1))
        approval = review.confirm("CONFIRM")
        lab.reserve("NETWORK-A")
        report = lab.run(review, approval, fabric)
        assert [row.status for row in report] == [Status.BLOCKED, Status.SKIPPED, Status.SKIPPED, Status.CREATED]
        assert lab.created == {"network-b"}

    def test_two_reviews_cannot_create_twice(self, fabric: Plan) -> None:
        """Two parallel operators share one atomic simulated inventory."""
        lab = Lab(fabric.evidence)
        reviews = [Review(fabric, timedelta(minutes=1)) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(lab.run, item, item.confirm("CONFIRM"), fabric) for item in reviews]
        reports = [attempt.result() for attempt in attempts]
        for index in range(len(fabric.actions)):
            statuses = [report[index].status for report in reports]
            assert statuses.count(Status.CREATED) == 1
        assert lab.created == {"network-a", "network-b", "fabric", "template"}

    def test_rejects_different_inventory(self, fabric: Plan) -> None:
        """Do not apply the old scope to a new destination."""
        lab = Lab(replace(fabric.evidence, destination=SiteScope("other-org", "other-site")))
        review = Review(fabric, timedelta(minutes=1))
        with pytest.raises(ValueError, match="inventory"):
            lab.run(review, review.confirm("CONFIRM"), fabric)
        assert lab.created == set()

    def test_expired_approval(self, fabric: Plan) -> None:
        """Expiry at the exact deadline stops execution without waiting for wall time."""
        lab = Lab(fabric.evidence)
        review = Review(fabric, timedelta(minutes=1))
        approval = review.confirm("CONFIRM")
        with patch("src.interfaces.campus_clone.domain.plan.approval.datetime") as clock:
            clock.now.return_value = fabric.evidence.observed_at + timedelta(minutes=1)
            with pytest.raises(ValueError, match="current"):
                lab.run(review, approval, fabric)
        assert lab.created == set()
        with pytest.raises(ValueError, match="approval"):
            lab.run(review, approval, fabric)


def test_clean_rehearsals_keep_independent_inventories(fabric: Plan) -> None:
    """An absent or empty failure map permits every dependency without sharing reservations."""
    first = Lab(fabric.evidence, failures=None)
    second = Lab(fabric.evidence, failures={})
    for lab in (first, second):
        assert lab.created == frozenset()
        review = Review(fabric, timedelta(minutes=1))
        results = lab.run(review, review.confirm("CONFIRM"), fabric)
        assert [result.status for result in results] == [Status.CREATED] * 4
        assert lab.created == {"network-a", "template", "fabric", "network-b"}


def test_expiry_between_actions(fabric: Plan) -> None:
    """Stop even independent work if evidence expires during a rehearsal."""
    lab = Lab(fabric.evidence)
    review = Review(fabric, timedelta(minutes=1))
    observed = fabric.evidence.observed_at
    expired = observed + timedelta(minutes=1)
    with patch("src.interfaces.campus_clone.domain.plan.simulation.datetime") as clock:
        clock.now.side_effect = [observed, expired, expired]
        results = lab.run(review, review.confirm("CONFIRM"), fabric)
    assert [row.status for row in results] == [Status.CREATED, Status.BLOCKED, Status.SKIPPED, Status.BLOCKED]
    assert "Repeat discovery" in results[-1].guidance
    assert lab.created == {"network-a"}
