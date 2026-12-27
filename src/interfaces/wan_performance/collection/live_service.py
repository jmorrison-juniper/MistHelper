"""Commit validated live observations before publishing a recent snapshot cache."""

import logging
from datetime import UTC, datetime
from typing import Any

from src.interfaces.wan_performance.collection.peer_insights import PeerQualityStats
from src.interfaces.wan_performance.collection.snapshot_client import GatewayInsights, SnapshotClient
from src.interfaces.wan_performance.collection.snapshot_records import SnapshotRecords
from src.interfaces.wan_performance.domain.identity import (
    CircuitIdentity,
    GatewayIdentity,
    IdentityValidator,
    PeerPathIdentity,
)
from src.interfaces.wan_performance.integration.history_repository import HistoryRepository
from src.interfaces.wan_performance.integration.refresh_store import RefreshStore

logger = logging.getLogger(__name__)


class LiveService:
    """Use existing session, configured history, and Redis without a background thread."""

    def __init__(self, session: Any, org_id: str, store: RefreshStore, history: HistoryRepository | None) -> None:
        """Accept public boundaries and the server-selected organization."""
        if session is None:
            raise ConnectionError("The portal has no configured Mist session.")
        self.session = session
        self.org_id = IdentityValidator.identifier(org_id, "org_id")
        self.store = store
        self.history = history

    def refresh(self, target: GatewayIdentity | None = None) -> dict[str, object]:
        """Collect bounded pages after shared admission. A scoped result never replaces the organization snapshot."""
        logger.info("Start the bounded operator WAN refresh for organization %s.", self.org_id)
        if self.history is None:
            raise ConnectionError("History is unavailable. WAN refresh requires the selected durable store.")
        if target is not None and target.site.org_id != self.org_id:
            raise ValueError("The selected gateway organization does not match the portal.")
        lease = self.store.acquire(self.org_id)
        snapshot = SnapshotClient(self.session, lease).collect(self.org_id, target)
        records = SnapshotRecords.build(snapshot)
        samples = SnapshotRecords.build_samples(snapshot)
        lease.check()
        self.history.upsert(records, samples)
        lease.check()
        self._publish(target, snapshot)  # A scoped result never replaces the organization entry.
        logger.debug(
            "Finished the bounded WAN refresh with %d hourly records and %d raw samples.",
            len(records),
            len(samples),
        )
        return snapshot

    def _publish(self, target: GatewayIdentity | None, snapshot: dict[str, object]) -> None:
        """Replace the organization entry only for an unscoped refresh, otherwise write the gateway entry."""
        if target is None:  # Publish the organization snapshot only when the collection covers the organization.
            self.store.publish(self.org_id, snapshot)
        else:  # Keep the organization entry and every other gateway entry unchanged.
            self.store.publish_gateway(self.org_id, target, snapshot)

    def refresh_port(self, target: CircuitIdentity) -> int:
        """Persist one completed port insight hour without replacing the recent snapshot."""
        logger.info("Start selected-port history refresh for organization %s.", self.org_id)
        if self.history is None:
            raise ConnectionError("History is unavailable. Port refresh requires the selected durable store.")
        port, observed_at = self._check_port(target)  # Read the cached row and its snapshot time.
        lease = self.store.acquire(self.org_id)
        insights = GatewayInsights(self.session, lease).collect_for_port(
            self.org_id, target, port.get("speed"), port.get("up"), observed_at
        )
        snapshot = {
            "org_id": self.org_id,
            "provenance": "live",
            "collected_at_utc": datetime.now(UTC).isoformat(),
            "ports": [],
            "peers": [],
            "insights": insights,
        }
        records = SnapshotRecords.build(snapshot)
        samples = SnapshotRecords.build_samples(snapshot)
        lease.check()
        self.history.upsert(records, samples)
        logger.debug(
            "Persisted %d selected-port hourly records and %d raw samples without snapshot publication.",
            len(records),
            len(samples),
        )
        return len(records)

    def refresh_peer(self, target: PeerPathIdentity) -> int:
        """Persist one selected peer quality hour without replacing the snapshot."""
        if self.history is None:
            raise ConnectionError("History is unavailable. Peer refresh requires the selected durable store.")
        if target.gateway.site.org_id != self.org_id:
            raise ValueError("The selected peer organization does not match the portal.")
        snapshot = self.store.cached(self.org_id, target.gateway)  # Prefer the selected gateway's current snapshot.
        if snapshot is None or target not in {record.identity for record in SnapshotRecords.build(snapshot)}:
            raise ValueError("The selected peer path is absent from the cached organization.")
        lease = self.store.acquire(self.org_id)
        samples = PeerQualityStats(self.session, lease).collect(target)
        records = tuple(sample.to_hourly() for sample in samples)
        lease.check()
        self.history.upsert(records, samples)
        logger.debug(
            "Persisted %d selected peer hourly records and %d raw samples.",
            len(records),
            len(samples),
        )
        return len(records)

    def _check_port(self, target: CircuitIdentity) -> tuple[dict[str, object], datetime | None]:
        """Refuse another organization or a port absent from the validated cached page."""
        if target.gateway.site.org_id != self.org_id:
            raise ValueError("The selected port organization does not match the portal.")
        cached = self.store.cached(self.org_id, target.gateway)  # Prefer the selected gateway's current snapshot.
        if cached is None:
            raise ValueError("The selected port is absent from the cached organization.")
        records = SnapshotRecords.build(cached)
        if target not in {record.identity for record in records}:
            raise ValueError("The selected port is absent from the cached organization.")
        for row in self._cached_port_rows(cached):
            if (
                row.get("org_id"),
                row.get("site_id"),
                row.get("mac"),
                row.get("port_id"),
            ) == (
                self.org_id,
                target.gateway.site.site_id,
                target.gateway.gateway_id,
                target.port_name,
            ):
                return row, self._snapshot_observed_at(cached)  # Return the row with the time that observed it.
        raise ValueError("The selected port has no matching cached speed and status row.")

    @staticmethod
    def _snapshot_observed_at(cached: dict[str, object]) -> datetime | None:
        """Read the snapshot collection time that places a cached port state in one hour."""
        value = cached.get("collected_at_utc")  # Read the collector's UTC timestamp from the snapshot.
        if not isinstance(value, str):  # A missing or non-text time cannot place the state.
            return None  # Leave the state unplaced so no full-hour coverage is assumed.
        try:  # A malformed time must not stop the operator refresh.
            observed = datetime.fromisoformat(value)  # Parse the ISO 8601 snapshot time.
        except ValueError:  # Reject the malformed value and keep the state unplaced.
            return None  # Leave the state unplaced so no full-hour coverage is assumed.
        return observed if observed.tzinfo is not None else None  # Require an aware time for the hour check.

    @staticmethod
    def _cached_port_rows(cached: dict[str, object]) -> list[dict[str, object]]:
        """Validate cached port metadata before resolving speed and current state."""
        raw_ports = cached.get("ports")
        if not isinstance(raw_ports, list):
            raise ValueError("The cached organization has no port metadata.")
        rows = []
        for raw_row in raw_ports:
            if not isinstance(raw_row, dict):
                raise ValueError("Cached port metadata must contain objects.")
            row: dict[str, object] = {}
            for key, value in raw_row.items():
                if not isinstance(key, str):
                    raise ValueError("Cached port metadata keys must be strings.")
                row[key] = value
            rows.append(row)
        return rows
