"""Check fail-closed refresh ownership and isolated snapshot cache behavior."""

import json
from unittest.mock import MagicMock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from src.interfaces.wan_performance.integration.refresh_store import RefreshLease, RefreshStore


def test_only_one_org_refresh_wins():
    """Use atomic Redis admission rather than worker-local locks."""
    client = MagicMock()
    client.set.side_effect = [True, None]
    store = RefreshStore(client)
    lease = store.acquire("org-one")
    assert isinstance(lease, RefreshLease)
    with pytest.raises(ConnectionError, match="cooldown"):
        store.acquire("org-one")
    assert client.set.call_args.kwargs == {"nx": True, "ex": 300}


def test_outage_cannot_start_refresh():
    """Do not replace failed shared admission with an in-memory owner."""
    client = MagicMock()
    client.set.side_effect = RedisConnectionError("unavailable")
    with pytest.raises(RedisConnectionError):
        RefreshStore(client).acquire("org-one")


def test_expired_or_replaced_lease_refuses_next_call():
    """Stop API collection when a lease no longer belongs to the collector."""
    client = MagicMock()
    client.get.return_value = "another-owner"
    with pytest.raises(ConnectionError, match="expired"):
        RefreshLease(client, "org-one", "owner").check()


def test_cache_keys_are_separate_and_preserve_provenance():
    """Keep expiring snapshots distinct from application history."""
    client = MagicMock()
    store = RefreshStore(client)
    snapshot = {"org_id": "org-one", "provenance": "live", "ports": [], "peers": []}
    store.publish("org-one", snapshot)
    key = client.set.call_args.args[0]
    assert key == "misthelper:wan:v1:snapshot:org-one"
    assert client.set.call_args.kwargs == {"ex": 3600}
    client.get.return_value = client.set.call_args.args[1]
    assert store.cached("org-one") == snapshot


def test_synthetic_or_wrong_org_cannot_be_cached():
    """Reject offline fixtures and tenant mixing before a Redis write."""
    client = MagicMock()
    store = RefreshStore(client)
    with pytest.raises(ValueError, match="live"):
        store.publish("org-one", {"org_id": "org-one", "provenance": "synthetic"})
    with pytest.raises(ValueError, match="organization"):
        store.publish("org-one", {"org_id": "another-org", "provenance": "live"})
    client.set.assert_not_called()


def test_malformed_json_cache_is_not_empty_success():
    """Report invalid cache data rather than an apparently empty organization."""
    client = MagicMock()
    client.get.return_value = "{broken"
    with pytest.raises(json.JSONDecodeError):
        RefreshStore(client).cached("org-one")


def test_selected_gateway_entry_is_separate_and_falls_back_to_organization():
    """Write only the selected gateway entry, then fall back to the organization entry when it is absent."""
    from src.interfaces.wan_performance.domain.identity import GatewayIdentity, SiteIdentity

    client = MagicMock()
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")
    gateway_snapshot = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": "2024-01-01T10:00:00+00:00",
        "ports": [{"org_id": "org-one", "site_id": "site-one", "mac": "aabbccddeeff", "port_id": "ge-0/0/0"}],
        "peers": [],
    }
    RefreshStore(client).publish_gateway("org-one", target, gateway_snapshot)
    assert client.set.call_args.args[0] == "misthelper:wan:v1:gateway-snapshot:org-one:site-one:aabbccddeeff"
    assert client.set.call_args.kwargs == {"ex": 3600}
    stored = client.set.call_args.args[1]
    org_snapshot = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": "2024-01-01T09:00:00+00:00",
        "ports": [],
        "peers": [],
    }
    store = RefreshStore(client)
    client.get.side_effect = lambda key: stored if "gateway-snapshot" in key else json.dumps(org_snapshot)
    assert store.cached("org-one", target) == {**gateway_snapshot, "scope": "gateway"}
    assert store.cached("org-one") == org_snapshot
    client.get.side_effect = lambda key: None if "gateway-snapshot" in key else json.dumps(org_snapshot)
    assert store.cached("org-one", target) == org_snapshot


def test_selected_gateway_entry_refuses_rows_from_another_gateway():
    """Refuse a gateway entry that names another gateway before any Redis write."""
    from src.interfaces.wan_performance.domain.identity import GatewayIdentity, SiteIdentity

    client = MagicMock()
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")
    foreign = {
        "org_id": "org-one",
        "provenance": "live",
        "ports": [{"org_id": "org-one", "site_id": "site-one", "mac": "112233445566", "port_id": "ge-0/0/0"}],
        "peers": [],
    }
    with pytest.raises(ValueError, match="selected gateway"):
        RefreshStore(client).publish_gateway("org-one", target, foreign)
    client.set.assert_not_called()


def test_newer_organization_snapshot_replaces_older_gateway_entry():
    """Return the organization snapshot when it is newer than the selected gateway entry."""
    from src.interfaces.wan_performance.domain.identity import GatewayIdentity, SiteIdentity

    client = MagicMock()
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")
    gateway_entry = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": "2024-01-01T10:00:00+00:00",
        "scope": "gateway",
        "ports": [],
        "peers": [],
    }
    organization = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": "2024-01-01T11:00:00+00:00",
        "ports": [],
        "peers": [],
    }
    client.get.side_effect = lambda key: json.dumps(gateway_entry if "gateway-snapshot" in key else organization)
    assert RefreshStore(client).cached("org-one", target) == organization


def test_empty_body_cache_is_not_empty_success():
    """Distinguish an absent cache key from an empty invalid JSON body."""
    client = MagicMock()
    client.get.return_value = b""
    with pytest.raises(json.JSONDecodeError):
        RefreshStore(client).cached("org-one")


@pytest.mark.parametrize("remaining", [0, 1, 59])
def test_nearly_expired_owner_cannot_start_another_request(remaining):
    """Reserve enough lease lifetime for the bounded request timeout."""
    client = MagicMock()
    client.get.return_value = "owner"
    client.ttl.return_value = remaining
    with pytest.raises(ConnectionError, match="expired"):
        RefreshLease(client, "org-one", "owner").check()


def test_current_owner_with_remaining_lifetime_can_continue():
    """Keep valid ownership without deleting or releasing its cooldown."""
    client = MagicMock()
    client.get.return_value = "owner"
    client.ttl.return_value = 200
    RefreshLease(client, "org-one", "owner").check()
    assert client.ttl.call_args.args == ("misthelper:wan:v1:refresh:org-one",)
    client.delete.assert_not_called()
