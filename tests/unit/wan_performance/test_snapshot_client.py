"""Verify bounded SDK collection without production credentials or automatic refresh."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.interfaces.wan_performance.collection.request_admission import StatsPageCollector
from src.interfaces.wan_performance.collection.snapshot_client import SnapshotClient
from src.interfaces.wan_performance.collection.snapshot_records import SnapshotRecords
from src.interfaces.wan_performance.domain.identity import GatewayIdentity, PeerPathIdentity, SiteIdentity


@pytest.fixture(autouse=True)
def isolated_gateway_insights():
    """Keep these port/peer tests isolated from the separately tested gateway SDK calls."""
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.GatewayInsights.collect",
        return_value={"samples": [], "partial": False},
    ):
        yield


def test_scope_keeps_missing_values_for_record_checks_and_refuses_another_site():
    """Let rows with missing scope values reach record checks, while a named foreign site stays refused."""
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")  # Select one gateway.
    SnapshotClient._scope([{"site_id": None, "mac": None}, {"site_id": "site-one", "mac": "aabbccddeeff"}], target)
    with pytest.raises(ValueError, match="do not match"):  # Refuse a row that names another site.
        SnapshotClient._scope([{"site_id": "site-two", "mac": "aabbccddeeff"}], target)


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 503])
def test_http_errors_stop_collection(status):
    """Do not persist partial success or retry a rejected request."""
    session = MagicMock()
    admission = MagicMock()
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            return_value=SimpleNamespace(status_code=status),
        ),
        patch("src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats") as peers,
    ):
        with pytest.raises(ConnectionError, match=str(status)):
            SnapshotClient(session, admission).collect("org-one")
    peers.assert_not_called()


def test_search_after_pages_preserve_all_rows_and_admission():
    """Follow only the supported cursor and admit each bounded request."""
    session = MagicMock()
    admission = MagicMock()
    first_port_page = SimpleNamespace(
        status_code=200,
        data={
            "results": [{"port_id": "ge-0/0/0"}],
            "total": 2,
            "next": "https://api.mist.com/api/v1/orgs/org-one/stats/ports?search_after=opaque-cursor",
        },
    )
    second_port_page = SimpleNamespace(
        status_code=200,
        data={"results": [{"port_id": "ge-0/0/1"}], "total": 2},
    )
    peers = SimpleNamespace(status_code=200, data={"results": [], "total": 0})
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            side_effect=[first_port_page, second_port_page],
        ) as port_call,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats",
            return_value=peers,
        ) as peer_call,
    ):
        result = SnapshotClient(session, admission).collect("org-one")
    assert [call.kwargs["search_after"] for call in port_call.call_args_list] == [None, "opaque-cursor"]
    assert port_call.call_args_list[0].args == (session, "org-one")
    assert port_call.call_args_list[0].kwargs == {
        "device_type": "gateway",
        "mac": None,
        "limit": 100,
        "search_after": None,
    }
    peer_call.assert_called_once_with(
        session,
        "org-one",
        mac=None,
        site_id=None,
        duration="1h",
        limit=100,
        search_after=None,
    )
    assert admission.check.call_count == 3
    assert result["ports"] == [{"port_id": "ge-0/0/0"}, {"port_id": "ge-0/0/1"}]
    assert result["partial"] is False


@pytest.mark.parametrize("site_id,mac", [("site-one", "aabbccddeeff"), ("site-two", "112233445566")])
def test_selected_pages_use_exact_sdk_filters(site_id, mac):
    """Scope both snapshot pages to either selected gateway without extra page requests."""
    session, admission = MagicMock(), MagicMock()
    target = GatewayIdentity(SiteIdentity("org-one", site_id), mac)
    row = {"site_id": site_id, "mac": mac}
    response = SimpleNamespace(status_code=200, data={"results": [row]})
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            return_value=response,
        ) as ports,
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats",
            return_value=response,
        ) as peers,
    ):
        result = SnapshotClient(session, admission).collect("org-one", target)
    ports.assert_called_once_with(session, "org-one", device_type="gateway", mac=mac, limit=100, search_after=None)
    peers.assert_called_once_with(
        session, "org-one", mac=mac, site_id=site_id, duration="1h", limit=100, search_after=None
    )
    assert result["ports"] == [row]
    assert result["peers"] == [row]
    assert admission.check.call_count == 2


@pytest.mark.parametrize(
    "count,metadata,partial",
    [(99, {}, False), (100, {}, True), (100, {"total": 100}, False), (100, {"total": 101}, True)],
)
def test_full_page_without_completeness_evidence_is_partial(count, metadata, partial):
    """Never label a capped page complete when the server supplies no total."""
    rows = [{"port_id": str(index)} for index in range(count)]
    returned, actual_partial = StatsPageCollector(MagicMock()).collect(
        lambda cursor: SimpleNamespace(status_code=200, data={"results": rows, **metadata}),
        "WAN port",
    )
    assert returned == rows
    assert actual_partial is partial


@pytest.mark.parametrize("field", ["site_id", "mac"])
def test_selected_pages_refuse_mismatched_returned_identity(field):
    """Stop before insight collection when a filtered page returns another gateway or site."""
    target = GatewayIdentity(SiteIdentity("org-one", "site-one"), "aabbccddeeff")
    row = {"site_id": "site-one", "mac": "aabbccddeeff", field: "different"}
    with (
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
            return_value=SimpleNamespace(status_code=200, data={"results": [row]}),
        ),
        patch(
            "src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats",
            return_value=SimpleNamespace(status_code=200, data={"results": []}),
        ),
        patch("src.interfaces.wan_performance.collection.snapshot_client.GatewayInsights.collect") as insights,
    ):
        with pytest.raises(ValueError, match="selected site and gateway"):
            SnapshotClient(MagicMock(), MagicMock()).collect("org-one", target)
    insights.assert_not_called()


def test_admission_failure_makes_zero_calls():
    """Refuse uncoordinated work when the shared lease is absent or expired."""
    admission = MagicMock()
    admission.check.side_effect = ConnectionError("lease unavailable")
    with patch("src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts") as call:
        with pytest.raises(ConnectionError, match="lease unavailable"):
            SnapshotClient(MagicMock(), admission).collect("org-one")
    call.assert_not_called()


def test_vpn_peer_rows_for_one_observation_yield_one_peer_sample():
    """Publish one peer sample when the search returns complementary rows for one observation."""
    tunnel_row = {
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": "aabbccddeeff",
        "port_id": "ge-0/0/1",
        "peer_site_id": "site-two",
        "peer_port_id": "ge-0/0/2",
        "peer_mac": "11:22:33:44:55:66",
        "type": "ipsec",
        "last_seen": 1704112440,
        "is_active": True,
        "up": True,
        "uptime": 1527128046,
    }
    quality_row = {**tunnel_row, "latency": 33.3, "mos": 4.2, "mtu": 1500}
    quality_row.pop("is_active")
    quality_row.pop("uptime")
    peers = SimpleNamespace(status_code=200, data={"results": [tunnel_row, quality_row], "total": 2})
    ports = SimpleNamespace(status_code=200, data={"results": [], "total": 0})
    with (
        patch("src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts", return_value=ports),
        patch("src.interfaces.wan_performance.collection.snapshot_client.searchOrgPeerPathStats", return_value=peers),
    ):
        result = SnapshotClient(MagicMock(), MagicMock()).collect("org-one")

    samples = SnapshotRecords.build_samples(result)  # Build the raw samples from the merged snapshot.
    peer_samples = [sample for sample in samples if isinstance(sample.identity, PeerPathIdentity)]
    assert len(result["peers"]) == 1
    assert len(peer_samples) == 1
    assert peer_samples[0].metrics["latency"].value == 33.3
    assert peer_samples[0].metrics["loss"].value is None


def test_malformed_result_is_not_empty_success():
    """Reject invalid SDK payloads instead of hiding response errors."""
    with patch(
        "src.interfaces.wan_performance.collection.snapshot_client.searchOrgSwOrGwPorts",
        return_value=SimpleNamespace(status_code=200, data={"results": "invalid"}),
    ):
        with pytest.raises(ValueError, match="results"):
            SnapshotClient(MagicMock(), MagicMock()).collect("org-one")
