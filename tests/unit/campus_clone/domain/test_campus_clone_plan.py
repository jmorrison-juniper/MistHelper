"""Verify that draft plans bind their contents without granting write permission."""

import json
import logging
from dataclasses import FrozenInstanceError, replace
from typing import cast

import pytest

from src.interfaces.campus_clone.domain.plan import DraftPlan, DraftPlanError


@pytest.fixture
def draft() -> DraftPlan:
    """Provide one draft with distinct documents for each plan field."""
    return DraftPlan(
        selection=b'{"source":"production","destination":"lab"}',
        evidence=b'[{"complete":false}]',
        mappings=b'[{"source":"192.0.2.0/24","destination":"198.51.100.0/24"}]',
        actions=b'[{"status":"blocked"}]',
    )


@pytest.mark.parametrize(
    ("field", "document"),
    [
        ("selection", b'{"source":"other","destination":"lab"}'),
        ("evidence", b'[{"complete":true}]'),
        ("mappings", b'[{"source":"192.0.2.0/24","destination":"203.0.113.0/24"}]'),
        ("actions", b'[{"status":"planned"}]'),
    ],
)
def test_fingerprint_binds_each_document(draft: DraftPlan, field: str, document: bytes) -> None:
    """Changing any document produces a different fingerprint."""
    assert replace(draft, **{field: document}).fingerprint != draft.fingerprint


def test_equivalent_json_has_one_fingerprint(draft: DraftPlan) -> None:
    """Whitespace and object key order do not alter the normalized draft."""
    equivalent = replace(draft, selection=b'{ "destination": "lab", "source": "production" }')
    assert equivalent.selection == draft.selection
    assert equivalent.fingerprint == draft.fingerprint


def test_draft_is_immutable_and_cannot_authorize_review_or_writes(draft: DraftPlan) -> None:
    """The immutable draft does not treat caller-supplied evidence as verified."""
    with pytest.raises(FrozenInstanceError):
        draft.selection = b"{}"
    assert draft.reviewable is False
    assert draft.write_authorized is False
    assert replace(draft, evidence=b'[{"complete":true}]').write_authorized is False


@pytest.mark.parametrize(
    ("field", "document"),
    [
        ("selection", b"[]"),
        ("evidence", b"{}"),
        ("mappings", b"[1]"),
        ("actions", b'[{"name":"a","name":"b"}]'),
        ("selection", b'{"number":1e999}'),
        ("selection", b'{"number":0.1}'),
        ("selection", b'{"number":NaN}'),
        ("selection", b"\xff"),
        ("selection", b'{"secret":"invalid"'),
    ],
)
def test_invalid_documents_fail_without_retaining_private_input(draft: DraftPlan, field: str, document: bytes) -> None:
    """Malformed documents fail without retaining the original parser exception."""
    with pytest.raises(DraftPlanError) as raised:
        replace(draft, **{field: document})
    assert raised.value.__context__ is None
    assert "secret" not in str(raised.value)


def test_non_bytes_are_rejected(draft: DraftPlan) -> None:
    """Mutable and non-byte inputs cannot enter an immutable draft."""
    with pytest.raises(DraftPlanError, match="JSON bytes"):
        replace(draft, selection=cast(bytes, bytearray(b"{}")))


def test_empty_body_is_rejected(draft: DraftPlan) -> None:
    """An empty document cannot stand in for a selection."""
    with pytest.raises(DraftPlanError, match="invalid JSON"):
        DraftPlan(b"", draft.evidence, draft.mappings, draft.actions)


def test_malformed_json_is_rejected(draft: DraftPlan) -> None:
    """A truncated evidence document cannot become a draft."""
    malformed = b'[{"complete":false}'
    with pytest.raises(json.JSONDecodeError):
        json.loads(malformed)
    with pytest.raises(DraftPlanError, match="invalid JSON"):
        DraftPlan(draft.selection, malformed, draft.mappings, draft.actions)


def test_default_representation_excludes_documents_and_fingerprint(draft: DraftPlan) -> None:
    """The default representation must not expose configuration data."""
    output = repr(draft)
    assert "production" not in output
    assert "192.0.2.0" not in output
    assert draft.fingerprint not in output


def test_invalid_document_logging_excludes_private_data(draft: DraftPlan, caplog: pytest.LogCaptureFixture) -> None:
    """Error logs name the problem without exposing a rejected document."""
    caplog.set_level(logging.DEBUG)
    with pytest.raises(DraftPlanError):
        replace(draft, selection=b'{"private-marker":NaN}')
    assert "invalid JSON or an invalid shape" in caplog.text
    assert "private-marker" not in caplog.text
