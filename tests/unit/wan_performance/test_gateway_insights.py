"""Verify independently authored gateway insight collection with synthetic SDK responses."""

import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.interfaces.wan_performance.collection.snapshot_client import (
    CachedPortStatus,
    GatewayInsights,
    PortQualityStats,
)
from src.interfaces.wan_performance.collection.snapshot_records import SnapshotRecords
from src.interfaces.wan_performance.domain.identity import CircuitIdentity, GatewayIdentity, SiteIdentity
from src.interfaces.wan_performance.integration.record_codec import RecordCodec

DEVICE_ID = "00000000-0000-0000-0000-000000000001"
TARGET = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")


class TestCachedGatewayStatistics:
    """Verify only independently documented discovery fields without transport or history."""

    @staticmethod
    def snapshot() -> tuple[dict[str, object], dict[str, object]]:
        """Create independent gateway metadata with exact zero and percentage values."""
        device: dict[str, object] = {
            **{"org_id": "org-one", "site_id": "site-one", "mac": TARGET.gateway_id, "type": "gateway"},
            "cpu_stat": {"usage": 125.25},
            "memory_stat": {"usage": 0},
            "uptime": 0,
            "last_seen": 0,
        }
        return {"org_id": "org-one", "provenance": "live", "insights": {"gateway": device}}, device

    def test_documented_units_preserve_zero_and_do_not_infer_percentage_bounds(self) -> None:
        """Retain reported numbers and separate observation time from metric sampling."""
        from src.interfaces.wan_performance.presentation.inspection.table import GatewayStatistics

        snapshot, _ = self.snapshot()
        statistics = GatewayStatistics.build(snapshot, "org-one", TARGET.to_dict())
        assert statistics is not None and statistics.rows == (
            ("Reported CPU usage", "125.25 %"),
            ("Reported memory usage", "0 %"),
            ("Reported device uptime", "0 seconds"),
            ("Gateway last observed", "1970-01-01T00:00:00+00:00 (0 epoch seconds)"),
        )

    @pytest.mark.parametrize(
        ("field", "value", "index"),
        [
            ("cpu_stat", {"usage": True}, 0),
            ("cpu_stat", {"usage": float("nan")}, 0),
            ("memory_stat", {"usage": float("inf")}, 1),
            ("memory_stat", "invalid", 1),
            ("uptime", -1, 2),
            ("uptime", 10**400, 2),
            ("last_seen", True, 3),
            ("last_seen", 1e20, 3),
        ],
    )
    def test_invalid_field_preserves_other_valid_statistics(self, field: str, value: object, index: int) -> None:
        """Reject malformed values without removing unrelated valid cached fields."""
        from src.interfaces.wan_performance.presentation.inspection.table import GatewayStatistics

        snapshot, device = self.snapshot()
        baseline = GatewayStatistics.build(snapshot, "org-one", TARGET.to_dict())
        device[field] = value
        statistics = GatewayStatistics.build(snapshot, "org-one", TARGET.to_dict())
        assert statistics is not None and statistics.rows[index][1].startswith("Unavailable:")
        rows = statistics.rows
        assert baseline is not None and all(
            row == baseline.rows[position] for position, row in enumerate(rows) if position != index
        )

    @pytest.mark.parametrize("snapshot", [None, {}, {"insights": {}}, {"insights": {"gateway": None}}])
    def test_absent_discovery_does_not_create_metrics(self, snapshot: dict[str, object] | None) -> None:
        """Report absent selected-gateway discovery without fabricating zero values."""
        from src.interfaces.wan_performance.presentation.inspection.table import GatewayStatistics

        statistics = GatewayStatistics.build(snapshot, "org-one", TARGET.to_dict())
        assert statistics is not None and len(statistics.rows) == 4
        rows = statistics.rows
        assert all(value == "Unavailable: no matching cached gateway discovery." for _, value in rows)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("org_id", "other-org"),
            ("site_id", "other-site"),
            ("mac", "other"),
            ("type", "ap"),
            ("snapshot.org_id", "other-org"),
            ("snapshot.provenance", "synthetic"),
        ],
    )
    def test_foreign_discovery_cannot_expose_its_fields(self, field: str, value: str) -> None:
        """Require exact tenant, site, gateway, and device-type membership."""
        from src.interfaces.wan_performance.presentation.inspection.table import GatewayStatistics

        snapshot, device = self.snapshot()
        (snapshot if field.startswith("snapshot.") else device)[field.removeprefix("snapshot.")] = value
        statistics = GatewayStatistics.build(snapshot, "org-one", TARGET.to_dict())
        assert statistics is not None and len(statistics.rows) == 4
        rows = statistics.rows
        assert all(value.startswith("Unavailable:") for _, value in rows)
        assert not any("125.25" in value for _, value in rows)


class TestCachedPortDetails:
    """Verify cached port configuration and complete VPN path counts without any request or history read."""

    @staticmethod
    def port(site_id: str, mac: str, port_id: str, **fields: object) -> dict[str, object]:
        """Create one synthetic cached port row for a gateway."""
        return {"org_id": "org-one", "site_id": site_id, "mac": mac, "port_id": port_id, **fields}

    @staticmethod
    def peer(port_id: str, peer_port_id: str, peer_mac: str | None, **fields: object) -> dict[str, object]:
        """Create one synthetic cached peer row on the selected gateway unless fields override it."""
        row: dict[str, object] = {
            "org_id": "org-one",
            "site_id": "site-one",
            "mac": TARGET.gateway_id,
            "port_id": port_id,
            "peer_site_id": "site-two",
            "peer_port_id": peer_port_id,
            "peer_mac": peer_mac,
            "type": "ipsec",
        }
        row.update(fields)
        return row

    @classmethod
    def snapshot(cls) -> dict[str, object]:
        """Create cached rows for the selected gateway, another gateway, and incomplete peer rows."""
        return {
            "org_id": "org-one",
            "provenance": "live",
            "ports": [
                cls.port(
                    "site-one",
                    TARGET.gateway_id,
                    "ge-0/0/1",
                    speed=1000,
                    full_duplex=True,
                    port_usage="wan",
                    disabled=False,
                    unconfigured=False,
                    port_mac="02:00:00:00:00:01",
                    rx_bps=125,
                    tx_bps=250,
                ),
                cls.port(
                    "site-one",
                    TARGET.gateway_id,
                    "ge-0/0/0",
                    speed=None,
                    full_duplex="yes",
                    port_usage="",
                    disabled=None,
                    unconfigured="no",
                    port_mac=7,
                    rx_bps=-1,
                    tx_bps=float("nan"),
                ),
                cls.port("site-two", "other-gateway", "ge-0/0/0", speed=100),
            ],
            "peers": [
                cls.peer("ge-0/0/1", "ge-0/0/9", "11:22:33:44:55:66"),
                cls.peer("ge-0/0/1", "ge-0/0/9", "11:22:33:44:55:66"),
                cls.peer("ge-0/0/1", "ge-0/0/8", "11:22:33:44:55:77"),
                cls.peer("ge-0/0/1", "ge-0/0/7", None),
                cls.peer("ge-0/0/1", "ge-0/0/6", "11:22:33:44:55:99", mac="other-gateway"),
            ],
            "peers_partial": False,
        }

    def test_selected_gateway_shows_documented_fields_and_counts_each_complete_path_once(self) -> None:
        """Show documented port fields for the selected gateway and count each distinct complete path once."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        details = PortDetails.build(self.snapshot(), "org-one", TARGET.to_dict())
        assert details is not None and details.message is None
        rows = {row.port_name: row for row in details.rows}
        assert list(rows) == ["ge-0/0/0", "ge-0/0/1"]
        assert rows["ge-0/0/1"].configuration == (
            ("Speed", "1000 Mbps"),
            ("Duplex", "Full duplex"),
            ("Port usage", "wan"),
            ("Disabled", "No"),
            ("Unconfigured", "No"),
            ("Port MAC", "02:00:00:00:00:01"),
        )
        assert (rows["ge-0/0/1"].receive, rows["ge-0/0/1"].transmit) == (
            "125 bit/s (last known)",
            "250 bit/s (last known)",
        )
        assert rows["ge-0/0/1"].paths == "2 complete VPN path(s) in the cache."

    def test_invalid_cached_values_stay_unknown_and_never_count_as_paths(self) -> None:
        """Keep text, null, negative, and non-finite cached values unknown without inventing a value."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        details = PortDetails.build(self.snapshot(), "org-one", TARGET.to_dict())
        assert details is not None and len(details.rows) == 2
        row = next(row for row in details.rows if row.port_name == "ge-0/0/0")
        assert row.configuration == (
            ("Speed", "Unknown: the cached port row has no valid speed."),
            ("Duplex", "Unknown: the cached port row has no duplex value."),
            ("Port usage", "Unknown: the cached port row has no port usage."),
            ("Disabled", "Unknown: the cached port row has no disabled value."),
            ("Unconfigured", "Unknown: the cached port row has no unconfigured value."),
            ("Port MAC", "Unknown: the cached port row has no port MAC."),
        )
        assert (row.receive, row.transmit) == (
            "Unknown: the cached port row has no valid last-known rate.",
            "Unknown: the cached port row has no valid last-known rate.",
        )
        assert row.paths == "0 complete VPN path(s) in the cache."

    def test_partial_peer_snapshot_marks_the_path_count_as_possibly_low(self) -> None:
        """Warn that a partial peer page can hide VPN paths instead of showing a healthy count."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        snapshot = self.snapshot()
        snapshot["peers_partial"] = True
        details = PortDetails.build(snapshot, "org-one", TARGET.to_dict())
        assert details is not None and details.message is None
        row = next(row for row in details.rows if row.port_name == "ge-0/0/1")
        assert row.paths == (
            "2 complete VPN path(s) in the cache. The peer snapshot is partial, so this count may be low."
        )

    @pytest.mark.parametrize(
        "snapshot",
        [
            None,
            {"org_id": "other-org", "provenance": "live", "ports": []},
            {"org_id": "org-one", "provenance": "synthetic", "ports": []},
        ],
    )
    def test_absent_or_foreign_cache_supplies_no_port_rows(self, snapshot: dict[str, object] | None) -> None:
        """Refuse an absent, foreign, or synthetic cache with an explicit message and no row."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        details = PortDetails.build(snapshot, "org-one", TARGET.to_dict())
        assert details is not None and details.rows == ()
        assert details.message == "No cached WAN port rows are available for this gateway."

    @pytest.mark.parametrize("ports", [[], "invalid"])
    def test_gateway_without_a_valid_cached_port_list_gets_an_explicit_empty_state(self, ports: object) -> None:
        """Name an empty or malformed port list instead of inventing port rows."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        details = PortDetails.build(
            {"org_id": "org-one", "provenance": "live", "ports": ports}, "org-one", TARGET.to_dict()
        )
        assert details is not None and details.rows == ()
        assert details.message == "No cached WAN ports match this gateway."

    def test_pages_without_a_selected_gateway_receive_no_port_details(self) -> None:
        """Keep the overview, site, and port pages free of gateway-only port details."""
        from src.interfaces.wan_performance.presentation.inspection.table import PortDetails

        assert PortDetails.build(self.snapshot(), "org-one", None) is None


@pytest.fixture(autouse=True)
def device_quality_response():
    """Keep selected-port stats tests on bounded synthetic responses."""
    from src.interfaces.wan_performance.collection import snapshot_client

    row = {
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": TARGET.gateway_id,
        "port_id": "ge-0/0/1",
        "loss": 0.25,
        "jitter": 4.5,
        "latency": 33.3,
        "up": True,
    }
    with (
        patch.object(
            snapshot_client,
            "searchOrgSwOrGwPorts",
            return_value=SimpleNamespace(status_code=200, data={"results": [row], "total": 1}),
        ) as request,
        patch.object(
            snapshot_client,
            "searchOrgDeviceEvents",
            return_value=SimpleNamespace(status_code=200, data={"results": []}),
        ),
    ):
        yield request


def test_selected_port_insights_collect_rates_and_raw_quality_with_bounded_calls(device_quality_response):
    """Collect rate insights and raw scalar quality from supported organization stats."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    target = CircuitIdentity(TARGET, "ge-0/0/1")
    device, metadata, series = responses("10m")
    session, admission = MagicMock(), MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ) as discovery,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ) as catalog,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ) as metrics,
    ):
        result = GatewayInsights(session, admission).collect_for_port("org-one", target, 100, "up")
    assert discovery.call_count == 1
    assert catalog.call_count == 1
    assert metrics.call_count == 2
    assert device_quality_response.call_count == 1
    assert admission.check.call_count == 6
    assert [call.args[3] for call in metrics.call_args_list] == ["rx_bps", "tx_bps"]
    assert all(call.kwargs["port_id"] == target.port_name for call in metrics.call_args_list)
    assert all(call.kwargs["limit"] == 6 and call.kwargs["page"] == 1 for call in metrics.call_args_list)
    device_quality_response.assert_called_once_with(
        session,
        "org-one",
        device_type="gateway",
        mac="aabbccddeeff",
        port_id=target.port_name,
        limit=100,
        search_after=None,
    )
    records = SnapshotRecords.build(
        {
            "org_id": "org-one",
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": result,
        }
    )
    assert len(records) == 1
    assert records[0].identity == target
    assert records[0].hour_start_utc.isoformat() == series.data["rt"][0]
    assert records[0].metrics["rx_bps"].value == 0
    assert records[0].metrics["tx_bps"].unit == "bit/s"
    assert records[0].metrics["avg_loss_pct"].unit == "unknown"
    assert records[0].metrics["avg_loss_pct"].value is None
    assert records[0].metrics["avg_jitter_ms"].value is None
    assert records[0].metrics["avg_latency_ms"].value is None
    assert records[0].metrics["utilization_pct"].raw_values == (0.0,) * 6
    assert RecordCodec.decode(RecordCodec.encode(records[0])) == records[0]
    samples = SnapshotRecords.build_samples(
        {
            "org_id": "org-one",
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": result,
        }
    )
    quality_samples = [sample for sample in samples if sample.timestamp_source == "poll"]
    assert len(quality_samples) == 1
    assert quality_samples[0].raw_fields == {"loss": 0.25, "jitter": 4.5, "latency": 33.3}


def test_port_quality_pages_filter_full_identity_and_preserve_partial_state():
    """Keep the exact selected port sample and mark the bounded search as partial."""
    target = CircuitIdentity(TARGET, "ge-0/0/1")
    other_port = {
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": TARGET.gateway_id,
        "port_id": "ge-0/0/2",
        "loss": 9,
        "jitter": 9,
        "latency": 9,
        "up": False,
    }
    selected_port = {
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": TARGET.gateway_id,
        "port_id": target.port_name,
        "loss": 0.25,
        "jitter": 4.5,
        "latency": 33.3,
        "up": True,
    }
    pages = [
        SimpleNamespace(
            status_code=200,
            data={
                "results": [other_port],
                "total": 10,
                "next": f"https://api.mist.com/api/v1/orgs/org-one/stats/ports?search_after=cursor-{index}",
            },
        )
        for index in range(1, 5)
    ]
    pages.append(
        SimpleNamespace(
            status_code=200,
            data={
                "results": [selected_port],
                "total": 10,
                "next": "https://api.mist.com/api/v1/orgs/org-one/stats/ports?search_after=cursor-5",
            },
        )
    )
    session, admission = MagicMock(), MagicMock()
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
        side_effect=pages,
    ) as search:
        result = PortQualityStats(session, admission).collect("org-one", target, datetime.now(UTC))

    assert result["partial"] is True
    assert result["quality_fields"] == {"loss": 0.25, "jitter": 4.5, "latency": 33.3, "up": True}
    assert [call.kwargs["search_after"] for call in search.call_args_list] == [
        None,
        "cursor-1",
        "cursor-2",
        "cursor-3",
        "cursor-4",
    ]
    assert admission.check.call_count == 5
    samples = SnapshotRecords.build_samples(
        {
            "org_id": "org-one",
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": {
                "gateway": {"org_id": "org-one", "site_id": "site-one", "mac": TARGET.gateway_id},
                "port_id": target.port_name,
                "samples": result["samples"],
                "quality_fields": result["quality_fields"],
                "quality_partial": result["partial"],
            },
        }
    )
    assert len(samples) == 1
    assert samples[0].identity == target
    assert samples[0].partial is True


def test_selected_port_maps_generic_results_for_each_requested_metric():
    """Map each requested metric from its documented generic results array."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    receive = SimpleNamespace(status_code=200, data={**series.data, "results": [None] * 6})
    transmit = SimpleNamespace(status_code=200, data={**series.data, "results": ["12"] * 6})
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ) as discovery,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            side_effect=[receive, transmit],
        ) as metrics,
    ):
        result = GatewayInsights(MagicMock(), MagicMock()).collect_for_port(
            "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, "up"
        )

    assert discovery.call_count == 1
    assert metrics.call_count == 2
    assert [call.args[3] for call in metrics.call_args_list] == ["rx_bps", "tx_bps"]
    assert [sample["value"] for sample in result["samples"][:2]] == [None, 12.0]
    assert [sample["metric"] for sample in result["samples"][2:5]] == [
        "avg_loss_pct",
        "avg_jitter_ms",
        "avg_latency_ms",
    ]
    records = SnapshotRecords.build(
        {
            "org_id": "org-one",
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": result,
        }
    )
    assert records[0].metrics["rx_bps"].value is None
    assert records[0].metrics["rx_bps"].missing_reason == "The API snapshot has no value."
    assert records[0].metrics["tx_bps"].value == 12


def test_raw_utilization_p95_and_congestion_durations_use_aligned_10_minute_samples():
    """Calculate local hourly p95 and observed threshold occupancy from raw samples."""
    timestamps = [f"2024-01-01T{hour:02d}:{minute:02d}:00+00:00" for minute in range(0, 60, 10) for hour in [12]]
    receive = {
        "metric": "rx_bps",
        "hour_start_utc": "2024-01-01T12:00:00+00:00",
        "points": [{"timestamp": timestamp, "value": 0.0} for timestamp in timestamps],
    }
    transmit_values = (50_000_000, 750_000_000, 850_000_000, 950_000_000, 100_000_000, 0)
    transmit = {
        "metric": "tx_bps",
        "hour_start_utc": receive["hour_start_utc"],
        "points": [
            {"timestamp": timestamp, "value": value}
            for timestamp, value in zip(timestamps, transmit_values, strict=True)
        ],
    }

    utilization = GatewayInsights._utilization([receive, transmit], 1000)

    assert utilization["raw_values"] == (5.0, 75.0, 85.0, 95.0, 10.0, 0.0)
    assert utilization["value"] == 95.0
    assert utilization["sample_count"] == 6
    assert utilization["coverage_fraction"] == 1
    assert [metric["value"] for metric in utilization["congestion_metrics"]] == [30, 20, 10]


def test_event_search_paginates_and_matches_only_the_selected_port():
    """Use the organization event cursor and source link-event duration semantics."""
    device, _, _ = responses()
    start = datetime(2024, 1, 1, 12, tzinfo=UTC)
    end = start + timedelta(hours=1)
    rows = [
        {
            "type": "GW_PORT_DOWN",
            "timestamp": (start + timedelta(minutes=10)).isoformat(),
            "text": "Port ge-0/0/1 down",
        },
        {"type": "GW_PORT_UP", "timestamp": (start + timedelta(minutes=40)).isoformat(), "port_id": "ge-0/0/1"},
        {"type": "GW_PORT_DOWN", "timestamp": (start + timedelta(minutes=20)).isoformat(), "port_id": "ge-0/0/10"},
    ]
    pages = [
        SimpleNamespace(status_code=200, data={"results": rows, "next": "/events?search_after=cursor%2Bone"}),
        SimpleNamespace(status_code=200, data={"results": []}),
    ]
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgDeviceEvents",
        side_effect=pages,
    ) as request:
        result = GatewayInsights(MagicMock(), MagicMock())._status_events(device, "ge-0/0/1", start, end, None)

    metrics = {metric["metric"]: metric for metric in result["metrics"]}
    assert result["complete"] is True
    assert (result["page_count"], result["event_count"]) == (2, 2)
    assert metrics["down_minutes"]["value"] == 30
    assert metrics["up_minutes"]["value"] == 20
    assert metrics["up_minutes"]["coverage_fraction"] == pytest.approx(50 / 60)
    assert metrics["flap_count"]["value"] == 1  # One DOWN-to-UP change is one flap, as in the source rule.
    assert request.call_args_list[0].kwargs["type"] == "GW_PORT_UP,GW_PORT_DOWN,GW_WAN_UP,GW_WAN_DOWN"
    assert request.call_args_list[1].kwargs["search_after"] == "cursor+one"


@pytest.mark.parametrize(("status", "expected"), [(True, (60, 0)), (False, (0, 60)), (None, (None, None))])
def test_no_event_window_uses_cached_state_only_as_source_fallback(status, expected):
    """Use cached state for a no-event hour and keep unknown status unknown."""
    end = datetime(2024, 1, 1, 13, tzinfo=UTC)
    cached = CachedPortStatus(status, end - timedelta(minutes=30))  # Observe the port inside the selected hour.
    metrics = {metric["metric"]: metric for metric in GatewayInsights._status_metrics([], end, cached, True)}
    assert (metrics["up_minutes"]["value"], metrics["down_minutes"]["value"]) == expected
    assert metrics["flap_count"]["value"] == 0


@pytest.mark.parametrize("observed_offset", [timedelta(minutes=5), timedelta(hours=-2)])
def test_no_event_window_ignores_cached_state_observed_outside_the_hour(observed_offset):
    """Refuse full-hour coverage from a cached status observed outside the selected hour."""
    end = datetime(2024, 1, 1, 13, tzinfo=UTC)
    cached = CachedPortStatus(True, end + observed_offset)  # Observe the port outside the selected hour.
    metrics = {metric["metric"]: metric for metric in GatewayInsights._status_metrics([], end, cached, True)}
    assert metrics["up_minutes"]["value"] is None  # No minutes come from an outside observation.
    assert metrics["down_minutes"]["value"] is None  # No minutes come from an outside observation.


@pytest.mark.parametrize(
    ("states", "expected_flaps"),
    [
        ([False, True], 1),  # One DOWN-to-UP change is one flap.
        ([True, True, False], 1),  # A repeated UP state adds no flap.
        ([True, False, True, False], 3),  # Each alternating change is one flap.
        ([False], 0),  # The first known state is not a flap.
    ],
)
def test_flap_count_counts_state_changes_not_events(states, expected_flaps):
    """Count changes between known states as the source does, not every event row."""
    start = datetime(2024, 1, 1, 12, tzinfo=UTC)  # Start of the selected hour.
    end = start + timedelta(hours=1)  # End of the selected hour.
    events = [  # Space events ten minutes apart in time order.
        (start + timedelta(minutes=10 * index), is_up) for index, is_up in enumerate(states)
    ]
    status_metrics = GatewayInsights._status_metrics(events, end, None, True)  # Compute status metrics for the hour.
    metrics = {metric["metric"]: metric for metric in status_metrics}  # Index status metrics by name.
    assert metrics["flap_count"]["value"] == expected_flaps  # Compare the counted flaps with the source rule.


@pytest.mark.parametrize(
    ("receive", "transmit", "expected"), [(150_000_000.0, 0.0, 100.0), (50_000_000.0, 80_000_000.0, 80.0)]
)
def test_utilization_is_capped_at_the_source_ceiling(receive, transmit, expected):
    """Cap displayed utilization at 100 percent while keeping lower valid values unchanged."""
    assert GatewayInsights._utilization_value(receive, transmit, 100) == expected  # Use the larger directional rate.


def test_event_search_page_cap_marks_status_unknown():
    """Do not treat a truncated status event window as complete availability."""
    device, _, _ = responses()
    start = datetime(2024, 1, 1, 12, tzinfo=UTC)
    next_page = SimpleNamespace(status_code=200, data={"results": [], "next": "/events?search_after=next"})
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgDeviceEvents",
        return_value=next_page,
    ) as request:
        result = GatewayInsights(MagicMock(), MagicMock())._status_events(
            device, "ge-0/0/1", start, start + timedelta(hours=1), None
        )
    assert result["complete"] is False
    assert result["page_count"] == 5
    assert request.call_count == 5
    assert all(metric["value"] is None for metric in result["metrics"])


@pytest.mark.parametrize("status", [400, 429, 500])
def test_event_search_http_errors_stop_the_port_history(status):
    """Propagate event API client, quota, and server failures."""
    device, _, _ = responses()
    start = datetime(2024, 1, 1, 12, tzinfo=UTC)
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgDeviceEvents",
        return_value=SimpleNamespace(status_code=status, data={}),
    ):
        with pytest.raises(ConnectionError, match=str(status)):
            GatewayInsights(MagicMock(), MagicMock())._status_events(
                device, "ge-0/0/1", start, start + timedelta(hours=1), None
            )


def test_event_search_timeout_is_not_converted_to_empty_status():
    """Propagate event request timeouts rather than storing zero flaps or healthy time."""
    device, _, _ = responses()
    start = datetime(2024, 1, 1, 12, tzinfo=UTC)
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgDeviceEvents",
        side_effect=TimeoutError("read timed out"),
    ):
        with pytest.raises(TimeoutError, match="read timed out"):
            GatewayInsights(MagicMock(), MagicMock())._status_events(
                device, "ge-0/0/1", start, start + timedelta(hours=1), None
            )


@pytest.mark.parametrize("violation", ["scope", "unit", "max_age", "interval", "alignment", "result_array"])
def test_selected_port_refuses_unverified_insight_contract(violation):
    """Do not assign an hourly port rate when catalog or returned alignment disagrees."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    if violation == "scope":
        metadata["rx_bps"]["scopes"] = ["client"]
    elif violation == "unit":
        metadata["rx_bps"]["unit"] = "ms"
    elif violation == "max_age":
        metadata["rx_bps"]["intervals"]["10m"]["max_age"] = 0
    elif violation == "interval":
        metadata["rx_bps"]["intervals"]["10m"]["interval"] = 300
    elif violation == "result_array":
        series.data.pop("results")
    else:
        series.data["rt"] = [datetime.now(UTC).isoformat()]
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        with pytest.raises(ValueError):
            GatewayInsights(MagicMock(), MagicMock()).collect_for_port(
                "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, "up"
            )


@pytest.mark.parametrize("failure", ["http_400", "http_500", "quota", "truncation"])
def test_selected_port_stops_on_request_failure_or_partial_hour(failure):
    """A rejected or paginated response cannot become complete persisted port history."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    admission = MagicMock()
    if failure == "quota":
        admission.check.side_effect = [None, None, ConnectionError("quota")]
    elif failure == "truncation":
        series.data["next"] = "/more"
    else:
        series.status_code = int(failure.removeprefix("http_"))
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        with pytest.raises((ConnectionError, ValueError)):
            GatewayInsights(MagicMock(), admission).collect_for_port(
                "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, "up"
            )


@pytest.mark.parametrize("empty", [False, True])
def test_selected_port_insights_persist_to_existing_sqlite_without_snapshot_change(tmp_path, empty):
    """Connect the bounded collector to actual configured-history serialization."""
    from src.interfaces.wan_performance.collection.live_service import LiveService
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity
    from src.interfaces.wan_performance.integration.sqlite_history import SQLiteHistory

    path = tmp_path / "application.db"
    sqlite3.connect(path).close()
    history = SQLiteHistory(path)
    device, metadata, series = responses("10m")
    if empty:
        series.data.update(rt=[], results=[])
    target = CircuitIdentity(TARGET, "ge-0/0/1")
    store = MagicMock()
    store.cached.return_value = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": datetime.now(UTC).isoformat(),
        "ports": [{**device, "port_id": target.port_name, "speed": 100}],
        "peers": [],
    }
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        assert LiveService(MagicMock(), "org-one", store, history).refresh_port(target) == 1
    start, end = (datetime.fromtimestamp(series.data[name], UTC) for name in ("start", "end"))
    retained = history.read(target, start, end)
    assert len(retained) == 1
    assert set(retained[0].metrics) == {
        "rx_bps",
        "tx_bps",
        "avg_loss_pct",
        "avg_jitter_ms",
        "avg_latency_ms",
        "utilization_pct",
        "congestion_minutes_over_70_pct",
        "congestion_minutes_over_80_pct",
        "congestion_minutes_over_90_pct",
        "up_minutes",
        "down_minutes",
        "flap_count",
    }
    assert retained[0].metrics["rx_bps"].value == (None if empty else 0)
    assert retained[0].metrics["rx_bps"].missing_reason == ("The API snapshot has no value." if empty else None)
    assert retained[0].hour_start_utc == start
    assert retained[0].identity == target
    assert store.acquire.return_value.check.call_count == 7
    store.publish.assert_not_called()


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_port_quality_http_errors_are_not_stored_as_empty_success(device_quality_response, status):
    """Stop a selected-port refresh when the quality request fails."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    device_quality_response.return_value.status_code = status
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        with pytest.raises(ConnectionError, match=str(status)):
            GatewayInsights(MagicMock(), MagicMock()).collect_for_port(
                "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, "up"
            )


def test_port_quality_timeout_is_not_stored_as_empty_success(device_quality_response):
    """Propagate a device insight timeout instead of writing missing metrics."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    device_quality_response.side_effect = TimeoutError("read timed out")
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        with pytest.raises(TimeoutError, match="read timed out"):
            GatewayInsights(MagicMock(), MagicMock()).collect_for_port(
                "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, "up"
            )


def test_port_quality_missing_arrays_remain_unknown(device_quality_response):
    """Persist missing scalar values as unknown without inventing zero samples."""
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity

    device, metadata, series = responses("10m")
    response = device_quality_response.return_value
    response.data["results"][0].update(loss=None, jitter=None, latency=None)
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        result = GatewayInsights(MagicMock(), MagicMock()).collect_for_port(
            "org-one", CircuitIdentity(TARGET, "ge-0/0/1"), 100, None
        )
    record = SnapshotRecords.build(
        {
            "org_id": "org-one",
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": result,
        }
    )[0]
    assert record.metrics["avg_loss_pct"].value is None
    assert record.metrics["avg_loss_pct"].missing_reason == "The API snapshot has no value."


def responses(interval="1h", status=200):
    """Build a bounded synthetic window with explicit catalog units and scope."""
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=1)
    device = {"id": DEVICE_ID, "org_id": "org-one", "site_id": "site-one", "mac": "aabbccddeeff"}
    interval_seconds = {"10m": 600, "1h": 3600}[interval]
    sample_count = {"10m": 6, "1h": 1}[interval]
    metadata = {
        name: {
            "unit": "bit/s",
            "type": "timeseries",
            "scopes": ["gateway"],
            "intervals": {
                "10m": {"interval": 600, "max_age": 86400},
                "1h": {"interval": 3600, "max_age": 7200},
            },
        }
        for name in ("rx_bps", "tx_bps")
    }
    series = {
        "start": int(start.timestamp()),
        "end": int(end.timestamp()),
        "interval": interval_seconds,
        "rt": [(start + timedelta(seconds=interval_seconds * index)).isoformat() for index in range(sample_count)],
        "results": [0] * sample_count,
    }
    return device, metadata, SimpleNamespace(status_code=status, data=series)


def test_insights_use_actual_device_uuid_catalog_and_generic_result_arrays():
    """Never derive a device UUID from its MAC or assume positional metric mapping."""
    device, metadata, series = responses("1h")
    session, admission = MagicMock(), MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device], next=None),
        ) as devices,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ) as metrics,
    ):
        result = GatewayInsights(session, admission).collect("org-one", TARGET)
    devices.assert_called_once_with(
        session, "org-one", type="gateway", site_id="site-one", mac="aabbccddeeff", limit=2, page=1
    )
    assert metrics.call_count == 2
    assert admission.check.call_count == 4
    assert metrics.call_args.kwargs["limit"] == 1
    assert metrics.call_args.kwargs["page"] == 1
    assert metrics.call_args.args[2] == DEVICE_ID
    assert [call.args[3] for call in metrics.call_args_list] == ["rx_bps", "tx_bps"]
    snapshot = {
        "org_id": "org-one",
        "collected_at_utc": datetime.now(UTC).isoformat(),
        "ports": [],
        "peers": [],
        "insights": result,
        "provenance": "live",
    }
    records = SnapshotRecords.build(snapshot)
    assert len(records) == 1
    assert isinstance(records[0].identity, GatewayIdentity)
    assert records[0].metrics["rx_bps"].value == 0
    assert records[0].metrics["rx_bps"].unit == "bit/s"
    assert RecordCodec.decode(RecordCodec.encode(records[0])) == records[0]


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_gateway_insight_http_errors_are_not_empty_success(status):
    """Refuse malformed or rejected discovery before additional SDK calls."""
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
        return_value=SimpleNamespace(status_code=status),
    ):
        with pytest.raises(ConnectionError, match=str(status)):
            GatewayInsights(MagicMock(), MagicMock()).collect("org-one", TARGET)


def test_selected_gateway_discovery_uses_exact_site_mac_and_returned_uuid():
    """Support a second selected gateway without deriving its UUID or increasing the request bound."""
    from src.interfaces.wan_performance.domain.identity import SiteIdentity

    device, metadata, series = responses("1h")
    device.update(id="00000000-0000-0000-0000-000000000002", site_id="site-two", mac="112233445566")
    target = GatewayIdentity(SiteIdentity("org-one", "site-two"), "112233445566")
    session, admission = MagicMock(), MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ) as discovery,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ) as metrics,
    ):
        result = GatewayInsights(session, admission).collect("org-one", target)
    discovery.assert_called_once_with(
        session, "org-one", type="gateway", site_id="site-two", mac="112233445566", limit=2, page=1
    )
    assert metrics.call_count == 2
    assert metrics.call_args.args[2] == device["id"]
    assert result["gateway"] == device
    assert result["partial"] is False
    assert admission.check.call_count == 4


@pytest.mark.parametrize("rows", ["wrong_site", "wrong_mac", "duplicate", "absent"])
def test_selected_gateway_rejects_ambiguous_or_mismatched_discovery(rows):
    """Never select another gateway after a scoped discovery mismatch."""
    from src.interfaces.wan_performance.domain.identity import SiteIdentity

    device, _, _ = responses()
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), device["mac"])
    if rows == "wrong_site":
        device["site_id"] = "another-site"
    elif rows == "wrong_mac":
        device["mac"] = "112233445566"
    data = [] if rows == "absent" else [device, device] if rows == "duplicate" else [device]
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=data),
        ),
        patch("src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics") as catalog,
    ):
        with pytest.raises(ValueError):
            GatewayInsights(MagicMock(), MagicMock()).collect("org-one", target)
    catalog.assert_not_called()


def test_overview_refresh_reads_both_stats_endpoints_without_gateway_discovery():
    """Keep both overview stats requests separate from gateway discovery."""
    from src.interfaces.wan_performance.collection.snapshot_client import SnapshotClient

    admission = MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            return_value=SimpleNamespace(status_code=200, data={"results": [], "total": 200}),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats",
            return_value=SimpleNamespace(status_code=200, data={"results": []}),
        ),
        patch("src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats") as discovery,
    ):
        result = SnapshotClient(MagicMock(), admission).collect("org-one")
    assert result["partial"] is True
    assert result["insights"] == {"samples": [], "partial": False}
    assert admission.check.call_count == 2
    discovery.assert_not_called()


@pytest.mark.parametrize("failure", ["http_400", "http_500", "admission"])
def test_selected_gateway_stops_on_metric_errors_or_lost_admission(failure):
    """Keep scoped metric requests under the same admission and HTTP failure contracts."""
    from src.interfaces.wan_performance.domain.identity import SiteIdentity

    device, metadata, series = responses()
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), device["mac"])
    admission = MagicMock()
    if failure == "admission":
        admission.check.side_effect = [None, None, ConnectionError("expired admission")]
    else:
        series.status_code = int(failure.removeprefix("http_"))
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ) as metrics,
    ):
        with pytest.raises(ConnectionError, match="expired admission" if failure == "admission" else "HTTP"):
            GatewayInsights(MagicMock(), admission).collect("org-one", target)
    assert metrics.call_count == (0 if failure == "admission" else 1)
    assert admission.check.call_count == 3


@pytest.mark.parametrize("body", [b"", b"{bad json"])
def test_gateway_discovery_rejects_empty_body_and_malformed_json(body):
    """Exercise actual SDK body parsing and stop before metric discovery."""
    from mistapi.__api_response import APIResponse
    from requests import Response

    response = Response()
    response.status_code = 200
    response._content = body
    parsed = APIResponse(response, "https://api.invalid/api/v1/orgs/org-one/stats/devices")
    with (
        patch("src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats", return_value=parsed),
        patch("src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics") as catalog,
    ):
        with pytest.raises(ValueError, match="array"):
            GatewayInsights(MagicMock(), MagicMock()).collect("org-one", TARGET)
    catalog.assert_not_called()
    assert parsed.raw_data == body.decode()


@pytest.mark.parametrize("change", ["alignment", "scope", "unit", "retention", "identity"])
def test_gateway_insights_reject_unverified_contracts(change):
    """Reject wrong tenant, units, scope, retention, and timestamp alignment."""
    device, metadata, series = responses()
    if change == "alignment":
        series.data["rt"] = []
    elif change == "identity":
        device["org_id"] = "another-org"
    elif change == "scope":
        metadata["rx_bps"]["scopes"] = ["ap"]
    elif change == "unit":
        metadata["rx_bps"]["unit"] = ""
    else:
        metadata["rx_bps"]["intervals"]["1h"]["max_age"] = 0
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device], next=None),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ),
    ):
        with pytest.raises(ValueError):
            GatewayInsights(MagicMock(), MagicMock()).collect("org-one", TARGET)


@pytest.mark.parametrize("empty_metrics", [(), ("rx_bps",), ("rx_bps", "tx_bps")])
@pytest.mark.parametrize("second_gateway", [False, True])
def test_bounded_refresh_persists_gateway_history_before_cache_publication(tmp_path, empty_metrics, second_gateway):
    """Connect the real collector, domain model, and existing-file SQLite repository."""
    from src.interfaces.wan_performance.collection.live_service import LiveService
    from src.interfaces.wan_performance.domain.identity import SiteIdentity
    from src.interfaces.wan_performance.integration.sqlite_history import SQLiteHistory

    path = tmp_path / "application.db"
    sqlite3.connect(path).close()
    repository = SQLiteHistory(path)
    device, metadata, series = responses()
    metric_responses = []
    for name in ("rx_bps", "tx_bps"):
        metric_data = dict(series.data)
        if len(empty_metrics) == 2:
            metric_data.update(rt=[], results=[])
        elif name in empty_metrics:
            metric_data["results"] = [None]
        metric_responses.append(SimpleNamespace(status_code=200, data=metric_data))
    port = {**device, "port_id": "ge-0/0/0", "rx_bps": 40, "tx_bps": 80}
    peer = {
        **port,
        "peer_mac": "11:22:33:44:55:66",
        "peer_site_id": "site-two",
        "peer_port_id": "ge-0/0/1",
        "type": "ipsec",
        "loss": 0,
        "latency": 10,
        "jitter": 2,
    }
    if second_gateway:
        device = {**device, "id": "00000000-0000-0000-0000-000000000002", "site_id": "site-two", "mac": "112233445566"}
        port = {**port, "site_id": device["site_id"], "mac": device["mac"]}
        peer = {**peer, "site_id": device["site_id"], "mac": device["mac"]}
    target = GatewayIdentity(SiteIdentity("org-one", device["site_id"]), device["mac"])
    store = MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            return_value=SimpleNamespace(status_code=200, data={"results": [port]}),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats",
            return_value=SimpleNamespace(status_code=200, data={"results": [peer]}),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device], next=None),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            side_effect=metric_responses,
        ),
    ):
        snapshot = LiveService(MagicMock(), "org-one", store, repository).refresh(target)
    identity = target
    start, end = (datetime.fromtimestamp(series.data[name], UTC) for name in ("start", "end"))
    records = repository.read(identity, start, end)
    assert len(records) == 1
    for name in ("rx_bps", "tx_bps"):
        metric = records[0].metrics[name]
        assert metric.value == (None if name in empty_metrics else 0)
        assert metric.unit == "bit/s"
        assert metric.missing_reason == ("The API snapshot has no value." if name in empty_metrics else None)
    observations = SnapshotRecords.build(snapshot)
    assert len(observations) == 3
    for record in observations:
        assert repository.read(record.identity, record.hour_start_utc, record.hour_start_utc + timedelta(hours=1)) == (
            record,
        )
    assert store.acquire.return_value.check.call_count == 8
    store.publish.assert_not_called()  # A selected gateway never replaces the organization entry.
    store.publish_gateway.assert_called_once_with("org-one", target, snapshot)


def test_repeated_selected_port_refresh_deduplicates_api_sample_times(tmp_path):
    """Persist API timestamps once across repeat refreshes and keep poll samples distinct."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch

    from src.interfaces.wan_performance.collection.live_service import LiveService
    from src.interfaces.wan_performance.domain.identity import CircuitIdentity
    from src.interfaces.wan_performance.integration.sqlite_history import SQLiteHistory

    path = tmp_path / "application.db"
    sqlite3.connect(path).close()
    repository = SQLiteHistory(path)
    device, metadata, series = responses("10m")
    target = CircuitIdentity(TARGET, "ge-0/0/1")
    store = MagicMock()
    store.cached.return_value = {
        "org_id": "org-one",
        "provenance": "live",
        "collected_at_utc": datetime.now(UTC).isoformat(),
        "ports": [
            {
                "org_id": "org-one",
                "site_id": "site-one",
                "mac": TARGET.gateway_id,
                "port_id": target.port_name,
                "speed": 100,
                "up": True,
            }
        ],
        "peers": [],
    }
    source_end = datetime.fromtimestamp(series.data["end"], UTC)
    collection_times = (source_end + timedelta(minutes=1), source_end + timedelta(minutes=2))

    class SnapshotClock(datetime):
        """Keep SDK timestamp parsing intact while fixing the requested window."""

        @classmethod
        def now(cls, tz=None):
            return source_end

    with (
        patch("src.interfaces.wan_performance.collection.snapshot_client.datetime", SnapshotClock),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listOrgDevicesStats",
            return_value=SimpleNamespace(status_code=200, data=[device]),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.listInsightMetrics",
            return_value=SimpleNamespace(status_code=200, data=metadata),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.getSiteInsightMetricsForGateway",
            return_value=series,
        ) as metric_request,
        patch("src.interfaces.wan_performance.collection.live_service.datetime") as poll_clock,
    ):
        poll_clock.now.side_effect = collection_times
        poll_clock.fromisoformat.side_effect = datetime.fromisoformat  # Keep snapshot time parsing real.
        service = LiveService(MagicMock(), "org-one", store, repository)
        service.refresh_port(target)
        service.refresh_port(target)

    start = datetime.fromtimestamp(series.data["start"], UTC)
    samples = repository.read_samples(target, start, collection_times[-1] + timedelta(seconds=1))
    api_samples = tuple(sample for sample in samples if sample.timestamp_source == "api")
    poll_samples = tuple(sample for sample in samples if sample.timestamp_source == "poll")

    assert metric_request.call_count == 4
    assert len(api_samples) == 6
    assert len({sample.sampled_at_utc for sample in api_samples}) == 6
    assert all(sample.collected_at_utc == collection_times[0] for sample in api_samples)
    assert len(poll_samples) == 2
    assert {sample.sampled_at_utc for sample in poll_samples} == set(collection_times)
