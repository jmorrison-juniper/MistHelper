"""Collect verified VPN peer scalars through bounded organization-stat pages."""

import logging
from datetime import UTC, datetime
from typing import Any, Protocol

from mistapi.api.v1.orgs.stats import searchOrgPeerPathStats

from src.interfaces.wan_performance.collection.request_admission import StatsPageCollector
from src.interfaces.wan_performance.collection.snapshot_records import PeerSnapshotMetrics
from src.interfaces.wan_performance.domain.identity import IdentityValidator, PeerPathIdentity
from src.interfaces.wan_performance.domain.measurement import SampleMeasurement

logger = logging.getLogger(__name__)


class RequestAdmission(Protocol):
    """Require shared ownership before each outgoing API request."""

    def check(self) -> None:
        """Raise when ownership or request admission is unavailable."""


class PeerQualityStats:
    """Collect one path from documented peer statistics without fake timestamps."""

    def __init__(self, session: Any, admission: RequestAdmission) -> None:
        """Use the selected portal session and its shared admission lease."""
        self.session = session
        self.admission = admission

    def collect(self, target: PeerPathIdentity) -> tuple[SampleMeasurement, ...]:
        """Search supported gateway and site filters, then match the full path locally."""
        org_id = target.gateway.site.org_id
        logger.info("Collect verified VPN peer stats for one full path identity.")
        rows, partial = StatsPageCollector(self.admission.check).collect(
            lambda cursor: searchOrgPeerPathStats(
                self.session,
                org_id,
                mac=target.gateway.gateway_id,
                site_id=target.gateway.site.site_id,
                duration="1h",
                limit=100,
                search_after=cursor,
            ),
            "VPN peer",
        )
        matches = PeerObservationMerger.merge(org_id, self._matching_rows(rows, target))  # Merge one observation.
        if not matches:
            raise IdentityValidator.AbsentRowError("VPN peer stats did not return the selected full path identity.")
        if len(matches) != 1:
            raise ValueError("VPN peer stats returned duplicate full identities without a sample timestamp.")
        collected_at = datetime.now(UTC)
        sample = PeerSnapshotMetrics.sample(matches[0], org_id, collected_at, collected_at, partial)
        logger.debug("Collected one VPN peer scalar sample with partial=%s.", partial)
        return (sample,)

    @staticmethod
    def _matching_rows(rows: list[dict[str, Any]], target: PeerPathIdentity) -> list[dict[str, Any]]:
        """Keep exact full path matches; a row without a complete path cannot match the target."""
        org_id = target.gateway.site.org_id  # Scope to the target organization.
        return [row for row in rows if PeerPathIdentity.try_from_stats_row(row, org_id) == target]  # Keep exact paths.


class PeerObservationMerger:
    """Combine VPN peer rows that describe one observation of one full path."""

    @classmethod
    def merge(cls, org_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep one row for each full path and last-seen time, and refuse fields that disagree."""
        logger.info("Merge VPN peer rows that share a full path and last-seen time.")  # Log before the merge.
        observations: dict[tuple[PeerPathIdentity, object], dict[str, Any]] = {}  # Index each observation once.
        merged: list[dict[str, Any]] = []  # Keep each observation at its first position in API order.
        for row in rows:  # Read each row once.
            identity = PeerPathIdentity.try_from_stats_row(row, org_id)  # Read the complete path when present.
            last_seen = row.get("last_seen")  # Read the observation time that proves one observation.
            if identity is None or last_seen is None:  # A row without both keys cannot prove a shared observation.
                merged.append(row)  # Leave the row unchanged for the existing checks.
                continue  # Move to the next row.
            key = (identity, last_seen)  # Group rows by the full path and the observation time.
            if key not in observations:  # The first row of an observation starts its merged record.
                observations[key] = dict(row)  # Copy the row so the source page stays unchanged.
                merged.append(observations[key])  # Keep the observation at its first position.
            else:  # A later row may supply fields that the first row lacks.
                cls._combine(observations[key], row, identity)  # Refuse any field that disagrees.
        logger.debug("Merged %d VPN peer rows into %d observations.", len(rows), len(merged))  # Log the result count.
        return merged

    @staticmethod
    def _combine(observation: dict[str, Any], row: dict[str, Any], identity: PeerPathIdentity) -> None:
        """Copy fields that only one row supplies and stop when two rows give different values."""
        for name, value in row.items():  # Compare each field of the later row.
            if value is None:  # An absent value adds no evidence about this observation.
                continue  # Keep the value that the earlier row supplied.
            existing = observation.get(name)  # Read the value that the earlier row supplied.
            if existing is None:  # The earlier row lacks this field, so this row fills it.
                observation[name] = value  # Add the field to the merged observation.
            elif existing != value:  # Two rows disagree on one field of one observation.
                raise SampleMeasurement.ConflictError.for_identity(  # Name only the sample family.
                    "WAN API response gives two values for one VPN peer field at one observation time.",
                    identity,
                )
