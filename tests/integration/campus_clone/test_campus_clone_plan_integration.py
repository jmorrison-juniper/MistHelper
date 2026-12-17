"""Verify that existing clone records can form a non-authorizing draft."""

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import pytest

from src.interfaces.campus_clone.domain.addressing.mapping import AddressMapping, MappingProvenance
from src.interfaces.campus_clone.domain.evidence import Evidence, EvidenceScope
from src.interfaces.campus_clone.domain.plan import DraftPlan, DraftPlanError
from src.interfaces.campus_clone.domain.selection import CloneSelection, SiteScope


def test_existing_records_bind_to_a_read_only_draft() -> None:
    """A changed evidence record changes the draft and never authorizes a write."""
    selection = CloneSelection(
        "operator", SiteScope("source", "site-a"), SiteScope("lab", "site-b"), ("fabric",), ("device",)
    )
    mapping = AddressMapping(
        "192.0.2.0/24",
        "198.51.100.0/24",
        "routing-domain",
        MappingProvenance("198.51.100.0/24", (), "inventory"),
    )
    evidence = Evidence(EvidenceScope("lab", "site-b"), datetime(2026, 12, 16, tzinfo=UTC), b"inventory")
    draft = DraftPlan(
        json.dumps(asdict(selection)).encode(),
        json.dumps([{"fingerprint": evidence.fingerprint, "complete": evidence.complete}]).encode(),
        json.dumps([asdict(mapping)]).encode(),
        b"[]",
    )
    updated = Evidence(evidence.scope, evidence.observed_at + timedelta(seconds=1), b"inventory")
    changed = replace(
        draft, evidence=json.dumps([{"fingerprint": updated.fingerprint, "complete": updated.complete}]).encode()
    )
    assert changed.fingerprint != draft.fingerprint
    assert draft.reviewable is False
    assert changed.write_authorized is False
    assert "198.51.100.0" not in repr(draft)


def test_empty_body_rejected_for_plan_selection() -> None:
    """An empty selection document cannot produce a draft."""
    with pytest.raises(DraftPlanError, match="invalid JSON"):
        DraftPlan(b"", b"[]", b"[]", b"[]")


def test_malformed_json_rejects_an_existing_evidence_record() -> None:
    """A truncated evidence serialization cannot produce a draft."""
    evidence = Evidence(EvidenceScope("lab", "site-b"), datetime(2026, 12, 16, tzinfo=UTC), b"inventory")
    malformed = json.dumps([{"fingerprint": evidence.fingerprint}]).encode()[:-1]
    with pytest.raises(json.JSONDecodeError):
        json.loads(malformed)
    with pytest.raises(DraftPlanError, match="invalid JSON"):
        DraftPlan(b"{}", malformed, b"[]", b"[]")
