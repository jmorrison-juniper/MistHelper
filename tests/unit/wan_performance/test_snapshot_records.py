"""Normalize controlled API snapshots without claiming full-hour observations."""

import json
from datetime import datetime

import pytest

from src.interfaces.wan_performance.collection.snapshot_records import SnapshotRates, SnapshotRecords, SnapshotStates
from src.interfaces.wan_performance.domain.identity import CircuitIdentity, IdentityValidator, PeerPathIdentity
from src.interfaces.wan_performance.domain.measurement import SampleMeasurement
from src.interfaces.wan_performance.integration.record_codec import RecordCodec, SampleReplayPolicy


def snapshot():
    """Supply independent records matching documented API identity fields."""
    return {
        "org_id": "org-one",
        "collected_at_utc": "2024-01-01T12:34:00+00:00",
        "provenance": "live",
        "ports": [
            {
                "org_id": "org-one",
                "site_id": "site-one",
                "mac": "aabbccddeeff",
                "port_id": "ge-0/0/0",
                "rx_bps": 40,
                "port_usage": "wan",
            }
        ],
        "peers": [
            {
                "org_id": "org-one",
                "site_id": "site-one",
                "mac": "aabbccddeeff",
                "port_id": "ge-0/0/0",
                "peer_mac": "11:22:33:44:55:66",
                "peer_port_id": "ge-0/0/1",
                "peer_site_id": "site-two",
                "type": "ipsec",
                "loss": 0,
            }
        ],
    }


def test_snapshot_hours_have_no_invented_coverage():
    """Use an observation-hour key without claiming a full-hour measurement."""
    records = SnapshotRecords.build(snapshot())
    assert len(records) == 2
    assert records[0].hour_start_utc.isoformat() == "2024-01-01T12:00:00+00:00"
    assert records[0].collected_at_utc.minute == 34
    assert records[0].metrics["rx_bps"].unit == "bit/s"
    assert records[0].metrics["rx_bps"].sample_count == 1
    assert records[0].metrics["rx_bps"].coverage_fraction is None
    assert records[1].metrics["loss"].value == 0
    assert records[1].metrics["loss"].unit == "%"


def test_snapshot_samples_keep_raw_scalars_and_full_identity():
    """Keep scalar stats at poll time without replacing the hourly projection."""
    data = snapshot()

    samples = SnapshotRecords.build_samples(data)

    assert len(samples) == 2
    assert samples[0].sampled_at_utc.isoformat() == data["collected_at_utc"]
    assert samples[0].raw_fields == {"loss": None, "jitter": None, "latency": None}
    assert samples[1].sampled_at_utc.isoformat() == data["collected_at_utc"]
    assert samples[1].identity == SnapshotRecords.build(data)[1].identity
    assert samples[1].raw_fields == {"loss": 0, "latency": None, "jitter": None, "mos": None, "last_seen": None}
    assert samples[1].metrics["loss"].value == 0


def incomplete_peer(data):
    """Return the complete peer row without its path type, which the path identity requires."""
    row = dict(data["peers"][0])  # Copy the complete row so the source snapshot stays valid.
    del row["type"]  # Remove one required path field to model the incomplete row.
    return row


def test_incomplete_peer_row_keeps_port_and_complete_peer_records():
    """Exclude one incomplete VPN peer row while keeping valid port and peer observations."""
    data = snapshot()
    data["peers"].append(incomplete_peer(data))  # Add the incomplete row beside the complete peer.

    records = SnapshotRecords.build(data)  # Build records from the mixed snapshot.
    states = SnapshotStates.build(data, records)  # Pair each retained row with its record.

    assert len(records) == 2  # Keep the valid port and the complete peer only.
    assert isinstance(records[0].identity, CircuitIdentity)  # Keep the valid port observation.
    assert isinstance(records[1].identity, PeerPathIdentity)  # Keep the complete peer observation.
    assert len(states) == 2  # Attach state only to retained observations.
    assert SnapshotRecords.partition_peers(data)[1] == 1  # Count the excluded row for the operator notice.


def test_incomplete_peer_row_adds_no_raw_sample():
    """Keep raw poll samples for retained rows only, so an excluded row never becomes a value."""
    data = snapshot()
    data["peers"].append(incomplete_peer(data))  # Add the incomplete row beside the complete peer.

    samples = SnapshotRecords.build_samples(data)  # Build raw samples from the mixed snapshot.

    assert len(samples) == 2  # One port sample and one complete peer sample remain.


def test_peer_identity_separates_missing_fields_from_a_foreign_organization():
    """Mark a missing peer path field as incomplete, while a row from another organization stays fatal."""
    row = dict(snapshot()["peers"][0])  # Start from the complete peer row in the synthetic snapshot.
    with pytest.raises(IdentityValidator.IncompleteRowError):  # Classify the missing field as an incomplete row.
        PeerPathIdentity.from_stats_row({**row, "peer_port_id": None}, "org-one")
    with pytest.raises(ValueError, match="organization") as foreign:  # Keep a foreign organization fatal.
        PeerPathIdentity.from_stats_row({**row, "org_id": "org-two"}, "org-one")
    assert not isinstance(foreign.value, IdentityValidator.IncompleteRowError)  # Never hide a tenant mismatch.


def test_peer_row_from_the_observed_live_schema_forms_a_path_without_site_id():
    """Key a VPN peer path from the fields that the live org response returns, without a remote site."""
    row = {  # Model one row as the org-wide peer search returned it, without peer_site_id.
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": "aabbccddeeff",
        "port_id": "ge-0/0/0",
        "peer_mac": "11:22:33:44:55:66",
        "peer_port_id": "ge-0/0/1",
        "type": "ipsec",
        "latency": 10,
        "mos": 4.2,
        "up": True,
        "is_active": True,
        "uptime": 3600,
        "last_seen": 1704112440,
    }
    snapshot = {  # Wrap the row in a live snapshot with no port rows.
        "org_id": "org-one",
        "collected_at_utc": "2024-01-01T12:34:00+00:00",
        "provenance": "live",
        "ports": [],
        "peers": [row],
    }

    identity = PeerPathIdentity.try_from_stats_row(row, "org-one")  # Form the path from the returned fields.
    samples = SnapshotRecords.build_samples(snapshot)  # Build samples from the observed row shape.

    assert identity == PeerPathIdentity.from_stats_row(row, "org-one")  # Keep the row instead of excluding it.
    remote_site_row = {**row, "peer_site_id": "site-two"}  # Add the optional remote site as metadata only.
    assert identity == PeerPathIdentity.from_stats_row(remote_site_row, "org-one")  # Ignore the site in the key.
    assert SnapshotRecords.partition_peers(snapshot)[1] == 0  # Count no excluded peer row.
    assert len(samples) == 1  # Publish the complete peer path as one sample.
    assert isinstance(samples[0].identity, PeerPathIdentity)  # Keep the sample keyed by the peer path.


def test_live_shaped_peer_rows_with_one_key_and_conflicting_metrics_still_fail_closed():
    """Keep a conflict when two observed-shape rows share one path key and disagree on a metric."""
    first = {  # One observed-shape peer row with the live path fields.
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": "aabbccddeeff",
        "port_id": "ge-0/0/0",
        "peer_mac": "11:22:33:44:55:66",
        "peer_port_id": "ge-0/0/1",
        "type": "ipsec",
        "latency": 10,
        "up": True,
        "last_seen": 1704112440,
    }
    second = {**first, "latency": 99}  # The same path key and observation time, with a different latency.
    snapshot = {  # Wrap both rows in one live snapshot with no port rows.
        "org_id": "org-one",
        "collected_at_utc": "2024-01-01T12:34:00+00:00",
        "provenance": "live",
        "ports": [],
        "peers": [first, second],
    }

    with pytest.raises(SampleMeasurement.ConflictError) as conflict:  # Stop before any sample is published.
        SampleReplayPolicy.unique(SnapshotRecords.build_samples(snapshot))

    assert conflict.value.family == "VPN peer"  # Name the affected family without any identifier.


def port_row(**changes):
    """Return one gateway port row classified as WAN, with the documented identity fields."""
    row = {  # One WAN port row with the documented identity fields.
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": "aabbccddeeff",
        "port_id": "ge-0/0/0",
        "rx_bps": 40,
        "port_usage": "wan",
    }
    row.update(changes)  # Apply the case-specific fields to the copy.
    return row


def port_snapshot(*ports):
    """Wrap gateway port rows in one live snapshot with no VPN peer rows."""
    return {  # Keep the live provenance and the poll time that the sample builder requires.
        "org_id": "org-one",
        "collected_at_utc": "2024-01-01T12:34:00+00:00",
        "provenance": "live",
        "ports": list(ports),
        "peers": [],
    }


def test_non_wan_port_conflicts_are_excluded_before_duplicate_detection():
    """Exclude non-WAN duplicate rows with conflicting values before the batch duplicate check."""
    data = port_snapshot(
        port_row(port_usage="lan", rx_bps=10),
        port_row(port_usage="lan", rx_bps=99),  # The same key with a different value, on a non-WAN port.
    )

    assert SnapshotRecords.partition_wan_ports(data)[1] == 2  # Count both non-WAN rows as excluded.
    samples = SnapshotRecords.build_samples(data)

    assert samples == ()  # No non-WAN port becomes a sample.
    assert SampleReplayPolicy.unique(samples) == ()  # The duplicate check has nothing to reject.


def test_wan_port_conflicts_block_the_batch():
    """Keep a conflict when two WAN port rows share one key and disagree on a value."""
    data = port_snapshot(
        port_row(rx_bps=10),
        port_row(rx_bps=99),  # The same WAN port key with a different value.
    )

    with pytest.raises(SampleMeasurement.ConflictError) as conflict:  # Stop before any sample is published.
        SampleReplayPolicy.unique(SnapshotRecords.build_samples(data))

    assert conflict.value.family == "port"  # Name the affected family without any identifier.
    assert "current refresh batch" in str(conflict.value)  # Name the batch path, because no store was read.
    assert "stored" not in str(conflict.value)  # Keep stored-data wording out of a batch conflict.


def test_identical_wan_port_duplicates_collapse_to_one_sample():
    """Collapse exact WAN port duplicates into one source observation for the batch."""
    data = port_snapshot(port_row(rx_bps=10), port_row(rx_bps=10))

    unique = SampleReplayPolicy.unique(SnapshotRecords.build_samples(data))

    assert len(unique) == 1  # One source observation remains.


@pytest.mark.parametrize("usage", [None, "", "lan", "WAN"])
def test_only_exact_wan_port_classification_is_sampled(usage):
    """Sample only the exact WAN classification, so unknown or differently cased usage stays out of samples."""
    row = port_row()
    if usage is None:
        del row["port_usage"]  # A row without the field has no WAN classification.
    else:
        row["port_usage"] = usage

    assert SnapshotRecords.partition_wan_ports(port_snapshot(row))[1] == 1  # Count the row as excluded.
    assert SnapshotRecords.build_samples(port_snapshot(row)) == ()  # No port sample is built from it.


def test_quality_sample_survives_when_no_rate_samples_exist():
    """Keep scalar stats even when the rate endpoint has no points."""
    data = snapshot()
    gateway = {
        "org_id": "org-one",
        "site_id": "site-one",
        "mac": "aabbccddeeff",
    }
    insight = {
        "gateway": gateway,
        "port_id": "ge-0/0/0",
        "samples": [],
        "quality_fields": {"loss": 0.1, "jitter": 2.0, "latency": 10.0, "up": True},
        "quality_partial": True,
    }

    samples = SnapshotRates.samples(insight, "org-one", datetime.fromisoformat(data["collected_at_utc"]))

    assert len(samples) == 1
    assert samples[0].partial is True
    assert samples[0].raw_fields == {"loss": 0.1, "jitter": 2.0, "latency": 10.0}
    assert samples[0].metrics["avg_loss_pct"].value is None


def rate_insight(values):
    """Create one gateway insight with values at the same API source time."""
    timestamp = "2024-01-01T12:00:00+00:00"  # Keep duplicate-key behavior deterministic.
    points = [{"timestamp": timestamp, "value": value} for value in values]  # Preserve collision order.
    return {  # Use the documented gateway and rate fields without adding a Mist request.
        "gateway": {"org_id": "org-one", "site_id": "site-one", "mac": "aabbccddeeff"},
        "port_id": "ge-0/0/0",
        "samples": [{"metric": "rx_bps", "unit": "bit/s", "points": points}],
    }  # Keep one metric key so only the duplicate values can cause a failure.


def test_rate_samples_reject_conflicting_duplicate_values():
    """Reject different values for one metric and API source time."""
    insight = rate_insight((10, 20))  # Model two conflicting values from one response.
    timestamp = insight["samples"][0]["points"][0]["timestamp"]  # Capture the source time for the error check.
    collected_at = datetime.fromisoformat("2024-01-01T12:34:00+00:00")  # Separate collection time from source time.

    with pytest.raises(  # Reject silently overwritten data before storage.
        SampleMeasurement.ConflictError, match="two values for one metric and timestamp"
    ) as error:
        SnapshotRates.samples(insight, "org-one", collected_at)  # Build before storage.

    assert timestamp in str(error.value)  # Identify the collision time without exposing device identity.
    assert error.value.family == "port"  # The rate insight in this test belongs to one WAN port.


def test_rate_samples_accept_identical_duplicate_values():
    """Collapse equal values at one metric and API source time to one sample."""
    insight = rate_insight((10, 10))  # Model a repeated identical point in one response.
    collected_at = datetime.fromisoformat("2024-01-01T12:34:00+00:00")  # Keep collection time deterministic.

    samples = SnapshotRates.samples(insight, "org-one", collected_at)  # Build one sample for the repeated point.

    assert len(samples) == 1  # Keep one source sample for the natural key.
    assert samples[0].metrics["rx_bps"].value == 10  # Preserve the identical measured rate.


def test_remote_peer_ports_have_distinct_path_keys():
    """Separate paths with the same local port and peer MAC."""
    first = snapshot()
    second = snapshot()
    second["peers"][0]["peer_port_id"] = "ge-0/0/2"
    assert SnapshotRecords.build(first)[1].natural_key != SnapshotRecords.build(second)[1].natural_key


def test_peer_history_codec_preserves_remote_port_identity():
    """Keep each peer path's remote port in durable history serialization."""
    record = SnapshotRecords.build(snapshot())[1]

    restored = RecordCodec.decode(RecordCodec.encode(record))

    assert restored == record
    assert restored.identity.peer_port_id == "ge-0/0/1"


def test_peer_history_codec_rejects_empty_body():
    """Reject an empty byte body after decoding its transport representation."""
    empty_body = b""
    with pytest.raises(json.JSONDecodeError):
        RecordCodec.decode(empty_body.decode("utf-8"))


def test_peer_history_codec_rejects_malformed_json():
    """Reject malformed stored JSON before it reaches history consumers."""
    with pytest.raises(json.JSONDecodeError):
        RecordCodec.decode("{")


def test_cross_org_row_is_rejected():
    """Validate tenant context before history or cache writes."""
    data = snapshot()
    data["ports"][0]["org_id"] = "another-org"
    with pytest.raises(ValueError, match="organization"):
        SnapshotRecords.build(data)


def test_byte_counters_do_not_become_rates():
    """Keep cumulative reboot counters out of utilization calculations."""
    data = snapshot()
    data["ports"][0].pop("rx_bps")
    data["ports"][0]["rx_bytes"] = 100000000
    record = SnapshotRecords.build(data)[0]
    assert record.metrics["rx_bps"].value is None
    assert "utilization" not in record.metrics


def test_compact_peer_mac_preserves_the_source_identifier():
    """Accept a compact hexadecimal MAC without changing its identity value."""
    data = snapshot()
    data["peers"][0]["peer_mac"] = "112233445566"
    assert SnapshotRecords.build(data)[1].identity.peer_mac == "112233445566"


@pytest.mark.parametrize(
    ("speed", "receive", "transmit", "expected"),
    [(1000, 0, 800000000, (0, 80)), (100, 70000000, 90000000, (70, 90)), (100, 150000000, 0, (100, 0))],
)
def test_port_utilization_uses_documented_mbps_speed(speed, receive, transmit, expected):
    """Convert gateway Mbps capacity into directional point-in-time percentages."""
    data = snapshot()
    data["ports"][0].update(speed=speed, rx_bps=receive, tx_bps=transmit)
    record = SnapshotRecords.build(data)[0]
    for name, value in zip(("rx_utilization_percent", "tx_utilization_percent"), expected, strict=True):
        assert record.metrics[name].value == value
        assert record.metrics[name].unit == "%"
        assert record.metrics[name].sample_count == 1
        assert record.metrics[name].coverage_fraction is None


@pytest.mark.parametrize("speed", [None, 0, -1, True, "1000", 1.5, float("inf")])
def test_unverified_capacity_keeps_utilization_unknown(speed):
    """Do not manufacture capacity from absent or invalid link-speed fields."""
    data = snapshot()
    data["ports"][0].update(speed=speed, tx_bps=0)
    record = SnapshotRecords.build(data)[0]
    assert record.metrics["rx_utilization_percent"].value is None
    assert record.metrics["tx_utilization_percent"].value is None
    assert record.metrics["rx_utilization_percent"].missing_reason == (
        "Utilization requires a valid rate and positive integer link speed in Mbps."
    )


@pytest.mark.parametrize("receive", [None, -1, True, "bad rate", float("nan"), float("inf")])
def test_invalid_port_rate_remains_unknown_without_discarding_other_direction(receive, caplog):
    """Keep valid observations while explicitly reporting an invalid optional port rate."""
    data = snapshot()
    data["ports"][0].update(speed=100, rx_bps=receive, tx_bps=50000000)
    record = SnapshotRecords.build(data)[0]
    assert record.metrics["rx_bps"].value is None
    assert record.metrics["rx_utilization_percent"].value is None
    assert record.metrics["tx_utilization_percent"].value == 50
    if receive is not None:
        assert "Invalid port snapshot rate" in caplog.text


def test_current_peer_state_keeps_boolean_and_epoch_semantics():
    """Render current state and reported uptime without calculating availability minutes."""
    from src.interfaces.wan_performance.collection.snapshot_records import SnapshotStates

    data = snapshot()
    data["ports"][0]["up"] = False
    data["peers"][0].update(up=True, is_active=False, uptime=0, last_seen=1704112440)
    records = SnapshotRecords.build(data)
    states = SnapshotStates.build(data, records)
    assert records[0].is_up_observation is False
    assert records[1].is_up_observation is True
    assert states[records[0].natural_key] == {"Current link state": "Down"}
    assert states[records[1].natural_key] == {
        "Current link state": "Up",
        "Redundant path": "Standby",
        "Gateway-reported uptime (s)": "0",
        "Last observed (UTC)": "2024-01-01T12:34:00+00:00",
    }
    assert "availability" not in records[1].metrics


@pytest.mark.parametrize(
    "values",
    [
        {"up": None, "is_active": None, "uptime": None, "last_seen": None},
        {"up": 1, "is_active": "true", "uptime": -1, "last_seen": "bad timestamp"},
        {"up": "false", "is_active": 0, "uptime": True, "last_seen": float("inf")},
    ],
)
def test_unknown_or_invalid_peer_state_does_not_become_healthy(values):
    """Keep absent and invalid metadata unknown rather than interpreting truthy values."""
    from src.interfaces.wan_performance.collection.snapshot_records import SnapshotStates

    data = snapshot()
    data["peers"][0].update(values)
    records = SnapshotRecords.build(data)
    states = SnapshotStates.build(data, records)[records[1].natural_key]
    assert states == {
        "Current link state": "Unknown",
        "Redundant path": "Unknown",
        "Gateway-reported uptime (s)": "Unknown",
        "Last observed (UTC)": "Unknown",
    }
    assert records[1].is_up_observation is None
