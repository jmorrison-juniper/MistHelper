"""Test the limited cached gateway port view for issue #5318."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.interfaces.portals.wan_dashboard.services import WanDashboardService
from src.interfaces.portals.wan_dashboard.services.gateway_detail import (
    CachedGatewayPortRows,
    CachedGatewayPortView,
)

ORG_ID = "org-local"  # Keep every snapshot in one fictional organization.
GATEWAY_MAC = "020000000001"  # Use a locally administered fictional gateway MAC.
PORT_MAC = "020000000101"  # Use a different fictional interface MAC.


def bulk_port(**overrides: Any) -> dict[str, Any]:
    """Return one fictional raw bulk WAN port row with counters and a gateway MAC."""
    row = {
        "port_id": "ge-0/0/0",
        "port_mac": PORT_MAC,
        "mac": GATEWAY_MAC,
        "port_usage": "wan",
        "up": True,
        "disabled": False,
        "speed": 1000,
        "rx_bytes": 2048,
        "tx_bytes": 4096,
        "rx_bps": 10,
        "tx_bps": 20,
    }  # Include counters so the test proves the view does not claim them.
    row.update(overrides)  # Apply only the field that one test changes.
    return row


def snapshot(ports: Any = None, **row_overrides: Any) -> dict[str, Any]:
    """Return one complete live worker snapshot with one gateway row."""
    gateway = {
        "device_id": "gw-a",
        "site_id": "site-a",
        "site_name": "Test Site",
        "name": "Gateway A",
        "mac": GATEWAY_MAC,
        "wan_port_count": 1,
        "ports": [bulk_port()] if ports is None else ports,
    }  # Mirror the overview row that the worker publishes.
    gateway.update(row_overrides)  # Apply one row change for a legacy-shape test.
    return {
        "schema_version": 1,
        "org_id": ORG_ID,
        "data_source": "live",
        "collected_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "data": [gateway],
    }  # Use the worker envelope with a current UTC collection time.


def service_for(value: Any, monkeypatch: pytest.MonkeyPatch) -> WanDashboardService:
    """Build the real dashboard service over one cached value and block every Mist read."""
    service = WanDashboardService(None, ORG_ID, cache=SimpleNamespace(get=lambda _key: value))
    blocked = MagicMock(side_effect=AssertionError("The detail view must not call Mist."))  # Fail on any read.
    monkeypatch.setattr(service, "_read_all", blocked)  # Block paginated organization reads.
    monkeypatch.setattr(service, "_read_one", blocked)  # Block per-device reads.
    return service


class TestCachedGatewayPortRows:
    """Prove which raw bulk fields reach the limited port rows."""

    def test_row_keeps_identity_link_state_and_speed_only(self) -> None:
        """Counters and configuration stay unavailable, and the port MAC replaces the gateway MAC."""
        rows = CachedGatewayPortRows.shape([bulk_port()])  # Shape one raw row that has counters.

        assert rows == [
            {
                "port_id": "ge-0/0/0",
                "name": "ge-0/0/0",
                "up": True,
                "mac": PORT_MAC,
                "speed": 1000.0,
                "wan_name": None,
                "description": None,
                "enabled": None,
                "gateway": None,
                "ip": None,
                "vlan_id": None,
                "netmask": None,
                "configuration_type": None,
                "override": None,
                "rx_bytes": None,
                "tx_bytes": None,
            }
        ]  # Enabled is not derived from link status, and no counter is claimed.

    def test_untyped_link_values_become_unavailable(self) -> None:
        """A non-boolean link status, an empty port MAC, and a negative speed stay unavailable."""
        rows = CachedGatewayPortRows.shape([bulk_port(up="true", port_mac="", speed=-1)])

        assert rows is not None and (rows[0]["up"], rows[0]["mac"], rows[0]["speed"]) == (None, None, None)

    def test_empty_port_list_is_a_valid_empty_result(self) -> None:
        """A gateway with no retained WAN rows has an empty, complete list."""
        assert CachedGatewayPortRows.shape([]) == []  # Zero cached rows are not a cache failure.

    @pytest.mark.parametrize(
        "source",
        [
            None,
            {"port_id": "ge-0/0/0"},
            [bulk_port(), "ge-0/0/1"],
            [bulk_port(port_id=None)],
            [bulk_port(port_id="")],
            [bulk_port(port_id="x" * 129)],
            [bulk_port(port_id="ge-0/0/\u00e9")],
            [bulk_port(port_id="..")],
        ],
        ids=["none", "object", "scalar-row", "no-id", "empty-id", "oversized-id", "unicode-id", "traversal-id"],
    )
    def test_malformed_rows_reject_the_whole_list(self, source: Any) -> None:
        """One malformed row makes the cached list incomplete, so no row is shown."""
        assert CachedGatewayPortRows.shape(source) is None  # Do not skip a malformed record silently.


class TestCachedGatewayPortView:
    """Prove the cache-only view states for one gateway."""

    def test_read_returns_partial_snapshot_detail(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A cached gateway returns its rows, the snapshot time, and unavailable peer paths."""
        cached = snapshot()  # Hold the worker snapshot that the cache returns.
        service = service_for(cached, monkeypatch)  # Use the real overview cache reader.
        overview = service.get_cached_overview(gateway_id="gw-a")  # Read the same snapshot freshness state.

        result = CachedGatewayPortView(service).read("gw-a")  # Read the limited detail view.

        assert result["status"] == "partial"  # The view always omits configuration and counters.
        assert result["stale"] is (overview["status"] == "stale")  # Inherit the overview freshness state.
        assert result["collected_at"] == cached["collected_at"]  # Use the snapshot envelope time.
        assert result["data_source"] == "live"  # Keep the live source marker.
        assert result["data"]["peers_by_port"] is None  # Peer paths are unavailable, not zero.
        assert result["data"]["unavailable"] == ["configuration", "counters", "peer_paths", "insights"]
        assert [row["port_id"] for row in result["data"]["ports"]] == ["ge-0/0/0"]  # Keep the cached row.
        assert result["notice"].endswith(CachedGatewayPortView.LIMITED_NOTICE)  # State the limited scope.

    def test_gateway_without_cached_ports_returns_empty_partial_detail(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A gateway with no WAN rows in the snapshot returns an empty port list."""
        service = service_for(snapshot(ports=[], wan_port_count=0), monkeypatch)  # Model a gateway with no WAN rows.

        result = CachedGatewayPortView(service).read("gw-a")

        assert (result["status"], result["data"]["ports"]) == ("partial", [])  # Keep the zero-row result explicit.

    @pytest.mark.parametrize(
        ("cached", "gateway_id", "status", "notice"),
        [
            (None, "gw-a", "unavailable", "No complete cached snapshot is available."),
            ("no-snapshot", "gw-a", "unavailable", "No complete cached snapshot is available."),
            ("snapshot", "gw-other", "forbidden", "Gateway is not in the active organization."),
            ("legacy-row", "gw-a", "unavailable", "Gateway port data is not in the cached snapshot."),
            ("bad-row", "gw-a", "unavailable", "Gateway port cache data is invalid."),
            ("snapshot", "gw a", "invalid", "Gateway identifier is invalid."),
            ("snapshot", "", "invalid", "Gateway identifier is invalid."),
        ],
        ids=["missing", "scalar", "foreign", "legacy-row", "bad-row", "space-id", "empty-id"],
    )
    def test_read_reports_each_non_data_state(
        self, cached: Any, gateway_id: str, status: str, notice: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Missing, foreign, legacy, malformed, and invalid requests return explicit states."""
        values = {
            "snapshot": snapshot(),
            "no-snapshot": "not-a-snapshot",
            "legacy-row": {**snapshot(), "data": [{"device_id": "gw-a", "site_id": "site-a", "name": "Gateway A"}]},
            "bad-row": snapshot(ports=[bulk_port(port_id=7)]),
        }  # Build each cached value from the named case.
        service = service_for(values.get(cached), monkeypatch)  # A None case keeps the cache empty.

        result = CachedGatewayPortView(service).read(gateway_id)

        assert (result["status"], result["data"], result["notice"]) == (status, [], notice)  # Show no rows.
