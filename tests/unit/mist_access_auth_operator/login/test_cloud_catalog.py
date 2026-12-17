"""Tests for the operator cloud catalog accessor, read from the installed mistapi catalog."""

from __future__ import annotations

import pytest
from mistapi.__api_session import CLOUDS

from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog, _read_choices


def test_choices_match_installed_catalog_in_order() -> None:
    """The accessor returns exactly the installed catalog rows, with only short and host keys."""
    expected = [{"short": row["short"], "host": row["host"]} for row in CLOUDS]  # Source of truth
    assert OperatorCloudCatalog.choices() == expected  # Same rows, same order


def test_choices_return_fresh_copies() -> None:
    """Mutating a returned list must not change the catalog for later callers."""
    first = OperatorCloudCatalog.choices()  # First caller
    first[0]["host"] = "tampered.example"  # Attempt to alter the returned dict
    assert OperatorCloudCatalog.choices()[0]["host"] != "tampered.example"  # Catalog unchanged


def test_accepts_only_exact_catalog_hosts() -> None:
    """A catalog host passes, and a near-miss or an empty value does not."""
    host = CLOUDS[0]["host"]  # A real catalog host
    assert OperatorCloudCatalog.accepts(host) is True  # Exact match
    assert OperatorCloudCatalog.accepts(host.upper()) is False  # No normalization
    assert OperatorCloudCatalog.accepts("api.example.com") is False  # Not in the catalog
    assert OperatorCloudCatalog.accepts(None) is False  # Absent value


def test_malformed_catalog_entry_fails_closed() -> None:
    """An entry without text fields stops the module instead of offering a broken cloud."""
    with pytest.raises(RuntimeError):
        _read_choices([{"short": "EMEA 01"}])  # Missing host


def test_empty_catalog_fails_closed() -> None:
    """An empty catalog stops the module instead of offering no cloud."""
    with pytest.raises(RuntimeError):
        _read_choices([])  # No rows at all
