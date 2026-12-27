"""Keep a selected gateway refresh separate from the organization snapshot."""

from unittest.mock import MagicMock, patch

import pytest

from src.interfaces.wan_performance.collection.live_service import LiveService
from src.interfaces.wan_performance.domain.identity import CircuitIdentity, GatewayIdentity, SiteIdentity

GATEWAY_ONE = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")
GATEWAY_TWO = GatewayIdentity(SiteIdentity("org-one", "site-two"), "112233445566")
SNAPSHOT_TIME = "2024-01-01T12:34:00+00:00"
NO_SAMPLES = {"samples": [], "partial": False}
COLLECT = "src.interfaces.wan_performance.collection.live_service.SnapshotClient.collect"
COLLECT_PORT = "src.interfaces.wan_performance.collection.live_service.GatewayInsights.collect_for_port"


def _snapshot(ports):
    """Build one live organization or gateway entry with the requested port rows."""
    return {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": SNAPSHOT_TIME,
        "ports": ports,
        "peers": [],
        "partial": False,
    }


def _port(site_id, mac, port_id="ge-0/0/0"):
    """Return one cached port row with its full gateway identity."""
    return {"org_id": "org-one", "site_id": site_id, "mac": mac, "port_id": port_id}


def test_unscoped_refresh_publishes_only_the_organization_entry():
    """Publish the organization snapshot when no gateway target is selected."""
    store, history = MagicMock(), MagicMock()
    snapshot = _snapshot([])
    with patch(COLLECT, return_value=snapshot):
        assert LiveService(MagicMock(), "org-one", store, history).refresh(None) == snapshot
    store.publish.assert_called_once_with("org-one", snapshot)
    store.publish_gateway.assert_not_called()


def test_selected_gateway_refresh_without_history_writes_no_gateway_entry():
    """Refuse a selected gateway refresh without a durable store, before any entry is written."""
    store = MagicMock()
    with patch(COLLECT, return_value=_snapshot([])) as collect:
        with pytest.raises(ConnectionError, match="History is unavailable"):
            LiveService(MagicMock(), "org-one", store, None).refresh(GATEWAY_ONE)  # No durable store is configured.
    collect.assert_not_called()  # The refusal happens before any Mist collection.
    store.publish_gateway.assert_not_called()  # No gateway entry is written.


def test_selected_gateway_refresh_writes_only_its_entry_after_history():
    """Persist history before the selected entry, and never call the organization publish."""
    store, history = MagicMock(), MagicMock()
    snapshot = _snapshot([])
    order = MagicMock()
    order.attach_mock(history.upsert, "write")
    order.attach_mock(store.publish_gateway, "publish_gateway")
    with patch(COLLECT, return_value=snapshot):
        assert LiveService(MagicMock(), "org-one", store, history).refresh(GATEWAY_ONE) == snapshot
    store.publish.assert_not_called()
    store.publish_gateway.assert_called_once_with("org-one", GATEWAY_ONE, snapshot)
    assert [call[0] for call in order.mock_calls] == ["write", "publish_gateway"]


def test_second_gateway_port_refresh_uses_organization_entry_after_first_gateway_refresh():
    """Refresh gateway one, then validate gateway two from the organization entry that still holds it."""
    store, history = MagicMock(), MagicMock()
    organization = _snapshot([_port("site-one", "aabbccddeeff"), _port("site-two", "112233445566")])
    gateway_one = _snapshot([_port("site-one", "aabbccddeeff")])
    store.cached.side_effect = lambda org_id, gateway=None: gateway_one if gateway == GATEWAY_ONE else organization
    service = LiveService(MagicMock(), "org-one", store, history)
    with patch(COLLECT, return_value=gateway_one):
        service.refresh(GATEWAY_ONE)
    with patch(COLLECT_PORT, return_value=NO_SAMPLES) as collect:
        assert service.refresh_port(CircuitIdentity(GATEWAY_TWO, "ge-0/0/0")) == 0
    collect.assert_called_once()
    store.publish.assert_not_called()


def test_port_refresh_accepts_port_present_only_in_selected_gateway_entry():
    """Validate a port from the selected gateway entry when the organization entry does not contain it."""
    store, history = MagicMock(), MagicMock()
    organization = _snapshot([_port("site-one", "aabbccddeeff")])
    gateway_entry = _snapshot([_port("site-two", "112233445566")])
    store.cached.side_effect = lambda org_id, gateway=None: gateway_entry if gateway == GATEWAY_TWO else organization
    with patch(COLLECT_PORT, return_value=NO_SAMPLES) as collect:
        result = LiveService(MagicMock(), "org-one", store, history).refresh_port(
            CircuitIdentity(GATEWAY_TWO, "ge-0/0/0")
        )
    assert result == 0
    collect.assert_called_once()
