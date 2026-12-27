"""Prove the backup checksum keeps its stored bytes and its type-sensitive equality."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from src.operations.execution.firmware_policy.recovery.backup import PolicyBackup
from tests.unit.prod_readiness.operations.execution.firmware.policy.fakes import ORG_ID, SITE_ID


def former_chunked_digest(records: list[dict[str, Any]]) -> str:
    """Hash records with the former per-chunk encoder that the stored checksums were written with."""
    digest = hashlib.sha256(b"[")  # Start the canonical list exactly as the former encoder did
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)  # Same options as production
    for index, record in enumerate(records):  # Visit each record in its stored order
        if index:  # Separate each pair of records with a comma
            digest.update(b",")
        for chunk in encoder.iterencode(record):  # Feed the pure Python encoder chunks to the hash
            digest.update(chunk.encode("utf-8"))
    digest.update(b"]")  # Close the canonical list
    return digest.hexdigest()  # Return the hexadecimal form that production returns


PAYLOAD_RECORD: dict[str, Any] = {
    "scope": "site",
    "id": SITE_ID,
    "settings": {"ssr": {"conductor_token": "x" * 121856}},
}  # Large fake settings value, sized like the scale test payload


@pytest.mark.parametrize(
    "records",
    [
        [],
        [{"scope": "org", "id": ORG_ID, "settings": {"ssr": {"conductor_token": "private-fixture"}}}],
        [{"nested": {"b": [1, 2.5, None, True, False], "a": {"text": "caf\u00e9 \u2603 \U0001f600"}}}],
        [PAYLOAD_RECORD],
    ],
)
def test_digest_keeps_the_former_chunked_bytes(records: list[dict[str, Any]]) -> None:
    """Stored checksums stay valid when the digest encodes each record with one call."""
    assert PolicyBackup.digest(records) == former_chunked_digest(records)


@pytest.mark.parametrize("left, right", [(True, 1), (1, 1.0), (0.0, -0.0)])
def test_digest_still_separates_values_that_python_equality_merges(left: Any, right: Any) -> None:
    """Checksums keep type-sensitive equality for values that Python treats as equal."""
    assert left == right  # Python equality merges these two values
    left_digest = PolicyBackup.digest([{"value": left}])  # Checksum of the first value
    right_digest = PolicyBackup.digest([{"value": right}])  # Checksum of the second value
    assert left_digest != right_digest  # The checksum separates values that Python equality merges
