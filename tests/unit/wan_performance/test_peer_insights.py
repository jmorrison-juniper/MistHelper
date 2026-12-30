"""Verify bounded peer-stat collection against documented scalar fields."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.interfaces.wan_performance.collection.peer_insights import PeerObservationMerger, PeerQualityStats
from src.interfaces.wan_performance.domain.identity import PeerPathIdentity
from src.interfaces.wan_performance.domain.measurement import SampleMeasurement

SOURCE_ROW = {
    "org_id": "org-one",
    "site_id": "site-one",
    "mac": "aabbccddeeff",
    "port_id": "ge-0/0/1",
    "peer_site_id": "site-two",
    "peer_port_id": "ge-0/0/2",
    "peer_mac": "11:22:33:44:55:66",
    "type": "ipsec",
    "latency": 33.3,
    "mos": 4.2,
    "last_seen": 1704112440,
    "up": True,
}
TARGET = PeerPathIdentity.from_stats_row(SOURCE_ROW, "org-one")


def response(rows: list[object], **metadata: object) -> SimpleNamespace:
    """Build one decoded statistics page with optional pagination metadata."""
    return SimpleNamespace(status_code=200, data={"results": rows, **metadata})


def next_page(cursor: str) -> str:
    """Return a server continuation with one opaque search-after cursor."""
    return f"https://api.mist.com/api/v1/orgs/org-one/stats/peers?search_after={cursor}"


def test_collect_uses_only_supported_peer_filters_and_retains_raw_fields() -> None:
    """Search supported gateway filters and store only peer-schema scalar fields."""
    session, admission = MagicMock(), MagicMock()
    row = deepcopy(SOURCE_ROW)
    row.update(loss=0.25, jitter=4.5, rx_bytes=1000)
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([row], total=1),
    ) as search:
        samples = PeerQualityStats(session, admission).collect(TARGET)

    search.assert_called_once_with(
        session,
        "org-one",
        mac="aabbccddeeff",
        site_id="site-one",
        duration="1h",
        limit=100,
        search_after=None,
    )
    admission.check.assert_called_once_with()
    assert len(samples) == 1
    assert samples[0].identity == TARGET
    assert samples[0].timestamp_source == "poll"
    assert samples[0].raw_fields == {
        "loss": 0.25,
        "latency": 33.3,
        "jitter": 4.5,
        "mos": 4.2,
        "last_seen": 1704112440,
    }
    assert samples[0].metrics["loss"].unit == "%"
    assert samples[0].metrics["loss"].value == 0.25
    assert samples[0].metrics["latency"].unit == "ms"
    assert samples[0].metrics["latency"].value == 33.3
    assert samples[0].metrics["jitter"].unit == "ms"
    assert samples[0].metrics["jitter"].value == 4.5
    assert samples[0].metrics["mos"].unit == "score"
    assert samples[0].metrics["mos"].value == 4.2
    assert samples[0].metrics["mos"].missing_reason is None


def test_targeted_lookup_skips_a_row_without_a_complete_path():
    """Match the selected full path even when another returned row lacks its remote site."""
    session, admission = MagicMock(), MagicMock()
    incomplete = deepcopy(SOURCE_ROW)  # Copy the source row before removing a required field.
    del incomplete["type"]  # Model a returned row that cannot form a full path identity.
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([incomplete, deepcopy(SOURCE_ROW)], total=2),
    ):
        samples = PeerQualityStats(session, admission).collect(TARGET)  # Run the bounded local match.
    assert len(samples) == 1  # Keep only the selected full path.
    assert samples[0].identity == TARGET  # Preserve the selected identity.


def test_collect_filters_multiple_paths_by_complete_identity() -> None:
    """Select the requested local and remote path when one gateway has multiple peers."""
    other_path = deepcopy(SOURCE_ROW)
    other_path["peer_port_id"] = "ge-0/0/3"
    other_path["peer_mac"] = "22:33:44:55:66:77"
    target_path = deepcopy(SOURCE_ROW)
    target_path["latency"] = 0
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([other_path, target_path], total=2),
    ):
        samples = PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)

    assert len(samples) == 1
    assert samples[0].identity == TARGET
    assert samples[0].raw_fields["latency"] == 0


def test_collect_pages_before_filtering_and_preserves_partial_state() -> None:
    """Follow a bounded cursor and retain the target found on the final allowed page."""
    pages = [
        response([], total=10, next=next_page("cursor-1")),
        response([], total=10, next=next_page("cursor-2")),
        response([], total=10, next=next_page("cursor-3")),
        response([], total=10, next=next_page("cursor-4")),
        response([deepcopy(SOURCE_ROW)], total=10, next=next_page("cursor-5")),
    ]
    session, admission = MagicMock(), MagicMock()
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        side_effect=pages,
    ) as search:
        samples = PeerQualityStats(session, admission).collect(TARGET)

    assert len(samples) == 1
    assert samples[0].partial is True
    assert [call.kwargs["search_after"] for call in search.call_args_list] == [
        None,
        "cursor-1",
        "cursor-2",
        "cursor-3",
        "cursor-4",
    ]
    assert admission.check.call_count == 5


def test_collect_rejects_duplicate_full_identity_without_source_timestamp() -> None:
    """Refuse ambiguous rows when the source schema has no sample timestamp."""
    row = {key: value for key, value in SOURCE_ROW.items() if key != "last_seen"}
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([row, deepcopy(row)], total=2),
    ):
        with pytest.raises(ValueError, match="duplicate full identities"):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)


def test_collect_merges_duplicate_rows_that_share_one_observation_time() -> None:
    """Merge rows for one full path and last-seen time, as the snapshot path does."""
    row = {**deepcopy(SOURCE_ROW), "last_seen": 1704112440}
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([row, deepcopy(row)], total=2),
    ):
        samples = PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)
    assert len(samples) == 1


def test_collect_refuses_conflicting_values_for_one_observation_time() -> None:
    """Keep rejecting two different values for one field of one observation."""
    from src.interfaces.wan_performance.domain.measurement import SampleMeasurement

    first = {**deepcopy(SOURCE_ROW), "last_seen": 1704112440, "probe": 1}
    second = {**deepcopy(SOURCE_ROW), "last_seen": 1704112440, "probe": 2}
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([first, second], total=2),
    ):
        with pytest.raises(SampleMeasurement.ConflictError):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)


def test_collect_rejects_missing_target_path() -> None:
    """Do not report an empty peer query as a successful selected-path refresh."""
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([], total=0),
    ):
        with pytest.raises(LookupError, match="selected full path identity"):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500, 503])
def test_collect_surfaces_http_failures(status: int) -> None:
    """Stop when a peer-stat page returns an HTTP failure."""
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=SimpleNamespace(status_code=status, data={}),
    ):
        with pytest.raises(ConnectionError, match=f"HTTP {status}"):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)


def test_collect_rejects_malformed_rows_and_repeated_cursors() -> None:
    """Reject malformed result shapes and pagination loops."""
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=response([None]),
    ):
        with pytest.raises(ValueError, match="bounded object page"):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)

    loop = response([], total=2, next=next_page("same"))
    with patch(
        "src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats",
        return_value=loop,
    ):
        with pytest.raises(ValueError, match="repeated a search-after cursor"):
            PeerQualityStats(MagicMock(), MagicMock()).collect(TARGET)


def test_collect_stops_before_api_call_when_admission_fails() -> None:
    """Require the shared request owner before every peer-stat page."""
    admission = MagicMock()
    admission.check.side_effect = ConnectionError("admission denied")
    with patch("src.interfaces.wan_performance.collection.peer_insights.searchOrgPeerPathStats") as search:
        with pytest.raises(ConnectionError, match="admission denied"):
            PeerQualityStats(MagicMock(), admission).collect(TARGET)
    search.assert_not_called()


TUNNEL_ROW = {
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
QUALITY_ROW = {
    "org_id": "org-one",
    "site_id": "site-one",
    "mac": "aabbccddeeff",
    "port_id": "ge-0/0/1",
    "peer_site_id": "site-two",
    "peer_port_id": "ge-0/0/2",
    "peer_mac": "11:22:33:44:55:66",
    "type": "ipsec",
    "last_seen": 1704112440,
    "latency": 33.3,
    "mos": 4.2,
    "mtu": 1500,
}


def test_merger_combines_complementary_rows_of_one_observation() -> None:
    """Combine the tunnel fields and quality fields that one observation returns in separate rows."""
    merged = PeerObservationMerger.merge("org-one", [deepcopy(TUNNEL_ROW), deepcopy(QUALITY_ROW)])
    assert len(merged) == 1
    assert merged[0]["latency"] == 33.3  # Keep the quality field from the second row.
    assert merged[0]["uptime"] == 1527128046  # Keep the tunnel field from the first row.


def test_merger_keeps_one_copy_of_identical_rows() -> None:
    """Collapse identical rows of one observation to one row."""
    assert PeerObservationMerger.merge("org-one", [deepcopy(QUALITY_ROW), deepcopy(QUALITY_ROW)]) == [QUALITY_ROW]


def test_merger_refuses_two_values_for_one_field_and_names_only_the_family() -> None:
    """Stop on disagreeing fields and expose the peer family without its values."""
    changed = {**deepcopy(QUALITY_ROW), "latency": 99.9}
    with pytest.raises(SampleMeasurement.ConflictError, match="two values for one VPN peer field") as error:
        PeerObservationMerger.merge("org-one", [deepcopy(QUALITY_ROW), changed])
    assert error.value.family == "VPN peer"
    assert "99.9" not in str(error.value)


def test_merger_keeps_rows_with_different_observation_times_separate() -> None:
    """Leave different last-seen times as distinct observations for the existing sample checks."""
    later = {**deepcopy(QUALITY_ROW), "last_seen": 1704112500}
    merged = PeerObservationMerger.merge("org-one", [deepcopy(QUALITY_ROW), later])
    assert [row["last_seen"] for row in merged] == [1704112440, 1704112500]


def test_merger_leaves_rows_without_a_shared_observation_unchanged() -> None:
    """Keep rows without last-seen time or a complete path exactly as the source supplied them."""
    no_time = {key: value for key, value in QUALITY_ROW.items() if key != "last_seen"}
    incomplete = {key: value for key, value in QUALITY_ROW.items() if key != "peer_mac"}
    merged = PeerObservationMerger.merge("org-one", [no_time, deepcopy(no_time), incomplete])
    assert merged == [no_time, no_time, incomplete]
