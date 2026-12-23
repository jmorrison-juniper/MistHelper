"""Test that incomplete campus clone evidence cannot claim a safe clone."""

import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest

from src.interfaces.campus_clone.domain.evidence import Evidence, EvidenceError, EvidenceScope


@pytest.fixture
def scope() -> EvidenceScope:
    """Provide one source scope."""
    return EvidenceScope(org_id="org-1", site_id="site-1")


@pytest.fixture
def observed_at() -> datetime:
    """Provide a fixed UTC observation time."""
    return datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_incomplete_evidence_does_not_store_raw_configuration(scope: EvidenceScope, observed_at: datetime) -> None:
    secret = b"sensitive-configuration"
    evidence = Evidence(scope=scope, observed_at=observed_at, normalized=secret)
    assert evidence.complete is False
    assert len(evidence.fingerprint) == 64
    assert secret.decode() not in repr(evidence)
    assert evidence.fingerprint not in repr(evidence)
    assert "normalized" not in asdict(evidence)


def test_fingerprint_binds_scope_time_and_content(scope: EvidenceScope, observed_at: datetime) -> None:
    evidence = Evidence(scope=scope, observed_at=observed_at, normalized=b"data")
    assert evidence.fingerprint == Evidence(scope=scope, observed_at=observed_at, normalized=b"data").fingerprint
    assert evidence.fingerprint != Evidence(scope=scope, observed_at=observed_at, normalized=b"other").fingerprint
    assert (
        evidence.fingerprint
        != Evidence(scope=EvidenceScope("org-2", "site-1"), observed_at=observed_at, normalized=b"data").fingerprint
    )
    assert (
        evidence.fingerprint
        != Evidence(scope=scope, observed_at=observed_at + timedelta(seconds=1), normalized=b"data").fingerprint
    )


def test_fingerprint_does_not_conflate_adjacent_scope_fields(observed_at: datetime) -> None:
    first = Evidence(scope=EvidenceScope("a", "bc"), observed_at=observed_at, normalized=b"data")
    second = Evidence(scope=EvidenceScope("ab", "c"), observed_at=observed_at, normalized=b"data")
    assert first.fingerprint != second.fingerprint


def test_evidence_logging_excludes_scope_and_content(
    scope: EvidenceScope, observed_at: datetime, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    Evidence(scope=scope, observed_at=observed_at, normalized=b"sensitive-configuration")
    assert "Calculating an incomplete evidence fingerprint" in caplog.text
    assert "sensitive-configuration" not in caplog.text
    assert scope.org_id not in caplog.text
    assert scope.site_id not in caplog.text


def test_caller_cannot_construct_complete_evidence(scope: EvidenceScope, observed_at: datetime) -> None:
    constructor: Callable[..., Evidence] = Evidence
    with pytest.raises(TypeError, match="complete") as raised:
        constructor(scope=scope, observed_at=observed_at, normalized=b"data", complete=True)
    assert "complete" in str(raised.value)


@pytest.mark.parametrize("value", ["", " ", "org id", "org\nid", 1, None])
def test_scope_rejects_invalid_identifiers(value: object) -> None:
    with pytest.raises(EvidenceError, match="identifier"):
        EvidenceScope(org_id=cast(str, value), site_id="site-1")


@pytest.mark.parametrize(
    "observed_at",
    [datetime(2026, 1, 1), datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1)))],
)
def test_evidence_requires_utc(scope: EvidenceScope, observed_at: datetime) -> None:
    with pytest.raises(EvidenceError, match="UTC"):
        Evidence(scope=scope, observed_at=observed_at, normalized=b"data")


def test_evidence_rejects_non_byte_content(scope: EvidenceScope, observed_at: datetime) -> None:
    with pytest.raises(EvidenceError, match="bytes"):
        Evidence(scope=scope, observed_at=observed_at, normalized=cast(bytes, "data"))


def test_evidence_rejects_an_invalid_scope(observed_at: datetime) -> None:
    with pytest.raises(EvidenceError, match="scope"):
        Evidence(scope=cast(EvidenceScope, "org-1"), observed_at=observed_at, normalized=b"data")
