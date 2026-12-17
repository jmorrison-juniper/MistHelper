"""Fail every test in this package closed if it reaches the network."""

import pytest

from tests.unit.mist_access_auth_operator.worker.fake_mist_http import block_network


@pytest.fixture(autouse=True)
def fail_closed_on_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block socket use for each test, so an unmocked request fails the test."""
    block_network(monkeypatch)  # Patch the socket entry points for this test only
