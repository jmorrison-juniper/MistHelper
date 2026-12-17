"""Tests for the verified Mist ``session_expiry`` profile boundary, in minutes, converted to seconds.

The schema bounds are 10 to 20160 minutes, so the verified seconds range is 600 to 1209600.
Each malformed value refuses the identity, and no value reaches an error message.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.mist.access.auth.operator.identity.errors import OperatorAuthenticationError
from src.mist.access.auth.operator.identity.identity import (
    identity_from_self_payload,
    session_lifetime_from_profile,
    validated_session_lifetime_seconds,
)

BASE_PAYLOAD: dict[str, Any] = {"id": "user-profile-1", "email": "op-profile@example.com", "privileges": []}


def _payload_with(session_expiry: Any) -> dict[str, Any]:
    """Return a valid self payload that carries one session_expiry value."""
    return {**BASE_PAYLOAD, "session_expiry": session_expiry}  # Only the profile field varies


def test_absent_session_expiry_leaves_the_lifetime_unset() -> None:
    """A self payload without session_expiry keeps the configured TTL, so the lifetime stays None."""
    identity = identity_from_self_payload(dict(BASE_PAYLOAD))  # No profile field at all
    assert identity.session_lifetime_seconds is None  # No profile cap


@pytest.mark.parametrize(("minutes", "seconds"), [(10, 600), (480, 28800), (20160, 1209600)])
def test_session_expiry_minutes_convert_to_seconds_at_both_bounds(minutes: int, seconds: int) -> None:
    """Each verified minute value becomes the same number of seconds times sixty, including both bounds."""
    identity = identity_from_self_payload(_payload_with(minutes))  # Verified profile value
    assert identity.session_lifetime_seconds == seconds  # Minutes converted once, here


@pytest.mark.parametrize("malformed", [9, 20161, 0, -1, True, False, 30.0, "30", None, [30], {"minutes": 30}])
def test_malformed_session_expiry_refuses_the_identity(malformed: Any) -> None:
    """Out-of-range, bool, float, text, null, and object values all refuse the identity explicitly."""
    with pytest.raises(OperatorAuthenticationError) as raised:  # Fail closed, not a default
        identity_from_self_payload(_payload_with(malformed))  # Malformed profile value
    assert str(raised.value) == "Mist self session_expiry is outside the verified range"  # Fixed text, no value


@pytest.mark.parametrize("empty", ["", [], {}])
def test_empty_session_expiry_values_refuse_the_identity(empty: Any) -> None:
    """An empty text, list, or object is not a minute count, so the identity is refused with the fixed text."""
    with pytest.raises(OperatorAuthenticationError) as raised:  # Fail closed, not a default lifetime
        identity_from_self_payload(_payload_with(empty))  # Empty profile value
    assert str(raised.value) == "Mist self session_expiry is outside the verified range"  # Fixed text, no value


def test_an_empty_payload_has_no_profile_field_so_the_lifetime_is_unset() -> None:
    """An empty payload carries no session_expiry, so the profile gives no lifetime cap."""
    assert session_lifetime_from_profile({}) is None  # No profile field means the configured TTL applies


@pytest.mark.parametrize(("seconds", "accepted"), [(600, True), (1209600, True), (599, False), (1209601, False)])
def test_worker_reply_seconds_use_the_same_bounds(seconds: int, accepted: bool) -> None:
    """A lifetime already in seconds is accepted only inside the verified seconds range."""
    if accepted:  # Inside the range, the value is returned unchanged
        assert validated_session_lifetime_seconds(seconds) == seconds  # Same value back
    else:  # Outside the range, the check refuses it
        with pytest.raises(OperatorAuthenticationError):  # Explicit refusal
            validated_session_lifetime_seconds(seconds)  # Out of range


@pytest.mark.parametrize("value", [True, "600", None, 600.0])
def test_worker_reply_seconds_refuse_bool_text_null_and_float(value: Any) -> None:
    """The worker value must be a whole number of seconds that is not a bool."""
    with pytest.raises(OperatorAuthenticationError):  # Each type is refused
        validated_session_lifetime_seconds(value)  # Not a whole number of seconds
