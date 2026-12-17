"""Tests that an operator session belongs to the process that opened it. Synthetic data, no Mist calls."""

from __future__ import annotations

import os

import pytest

from src.mist.access.auth.operator.identity.identity import OperatorIdentity
from src.mist.access.auth.operator.sessions.session_store import OperatorSession, OperatorSessionStore

IDENTITY = OperatorIdentity(mist_user_id="aaaaaaaa-0000-0000-0000-00000000000a", email="op@example.com")  # Synthetic


def test_session_resolves_in_the_process_that_opened_it() -> None:
    """The owning process resolves its own session."""
    store = OperatorSessionStore()
    token = store.open_session(IDENTITY, object())
    resolved = store.resolve(token)  # Session the owning process resolves for this browser token
    assert (
        isinstance(resolved, OperatorSession) and resolved.identity == IDENTITY
    )  # Same process, and the operator that logged in


def test_session_is_refused_in_another_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A different process cannot resolve the session, because its worker handles belong to the owner."""
    store = OperatorSessionStore()
    token = store.open_session(IDENTITY, object())
    other_pid = os.getpid() + 1  # Any id other than the owner, standing in for a second process
    monkeypatch.setattr(os, "getpid", lambda: other_pid)  # The resolving process reports another id
    assert store.resolve(token) is None  # Fail closed, so the caller sees an unknown session


def test_session_cannot_be_opened_from_another_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A second process cannot create a session in this store."""
    store = OperatorSessionStore()
    other_pid = os.getpid() + 1  # Any id other than the owner
    monkeypatch.setattr(os, "getpid", lambda: other_pid)  # The opening process reports another id
    with pytest.raises(RuntimeError):  # Refused before any state changes
        store.open_session(IDENTITY, object())
