"""Build a limited gateway port view from the cached WAN overview snapshot.

The approved worker publishes one organization overview. Each overview row keeps
the raw bulk WAN port rows that Mist returned for its gateway. This module shows
only the port identity, link status, and link speed from those rows. It makes no
Mist request and reads no cache key other than the overview snapshot.
"""

from __future__ import annotations

import logging
from typing import Any

from src.interfaces.portals.wan_dashboard.services import WanDashboardService, WanDataNormalizer

logger = logging.getLogger(__name__)  # Keep detail-view records under one module name.


class CachedGatewayPortRows:
    """Convert raw bulk WAN port rows into limited detail rows."""

    UNAVAILABLE_FIELDS = (
        "wan_name",
        "description",
        "enabled",
        "gateway",
        "ip",
        "vlan_id",
        "netmask",
        "configuration_type",
        "override",
        "rx_bytes",
        "tx_bytes",
    )  # The bulk snapshot holds no port configuration, and this view does not claim traffic counters.

    @classmethod
    def shape(cls, source: object) -> list[dict[str, Any]] | None:
        """Return limited rows in snapshot order, or None when one cached row is malformed."""
        if not isinstance(source, list):  # A cached gateway must hold a list of port rows.
            return None  # Report the malformed cache value instead of an empty port list.
        rows: list[dict[str, Any]] = []  # Collect only rows with a valid port identity.
        for port in source:  # Keep the Mist order that the overview snapshot preserved.
            row = cls._row(port)  # Copy only the identity, link status, and link speed.
            if row is None:  # One malformed row makes the cached port list incomplete.
                return None  # Do not skip a record without a report.
            rows.append(row)  # Keep the validated limited row.
        return rows  # Every cached port row passed validation.

    @classmethod
    def _row(cls, port: object) -> dict[str, Any] | None:
        """Return one limited port row, or None when its identity is invalid."""
        if not isinstance(port, dict):  # A port row must be an object.
            return None  # Reject a scalar or list member.
        port_id = port.get("port_id")  # Read the Mist interface name, for example ge-0/0/0.
        if not isinstance(port_id, str) or not WanDataNormalizer.identifier(port_id, port=True):
            return None  # Later traffic and Insights routes need a route-safe port identifier.
        up = port.get("up")  # Read the link status that Mist reported at collection time.
        port_mac = port.get("port_mac")  # Use the interface MAC, never the gateway MAC in the "mac" field.
        return {
            "port_id": port_id,
            "name": port_id,
            "up": up if isinstance(up, bool) else None,
            "mac": port_mac if isinstance(port_mac, str) and port_mac else None,
            "speed": WanDataNormalizer.numeric(port.get("speed")),
            **dict.fromkeys(cls.UNAVAILABLE_FIELDS),
        }  # Absent values stay None, so the page shows them as unavailable.


class CachedGatewayPortView:
    """Serve one gateway's limited port view from the cached overview without a Mist request."""

    UNAVAILABLE_SECTIONS = ("configuration", "counters", "peer_paths", "insights")
    LIMITED_NOTICE = (
        "This view shows WAN port identity, link status, and link speed from the cached snapshot only. "
        "Port configuration, traffic counters, VPN peer paths, and WAN Insights are unavailable."
    )

    def __init__(self, service: WanDashboardService) -> None:
        """Bind the organization-scoped dashboard service that owns the overview cache."""
        self._service = service  # Reuse the shared cache reader and its stale-data rules.

    def read(self, gateway_id: str) -> dict[str, Any]:
        """Return the limited view for one gateway in the cached organization snapshot."""
        if not WanDataNormalizer.identifier(gateway_id):  # Keep identifier validation at the service boundary.
            return self._state("invalid", "Gateway identifier is invalid.")
        logger.info("wan dashboard cached gateway port view started")  # Record the cache read without identifiers.
        overview = self._service.get_cached_overview(gateway_id=gateway_id)  # Read the snapshot only.
        if overview.get("status") not in {"ok", "stale", "empty"}:  # A missing or invalid snapshot has no ports.
            logger.debug("wan dashboard cached gateway port view ended with %s", overview.get("status"))
            return overview  # Keep the unavailable state and its notice from the overview read.
        gateway = self._gateway(overview.get("data"), gateway_id)  # Find the exact gateway in the snapshot.
        if gateway is None:  # Do not confirm that a gateway outside the snapshot exists.
            logger.debug("wan dashboard cached gateway port view ended with forbidden")  # Record the access result.
            return self._state("forbidden", "Gateway is not in the active organization.")
        result = self._view(overview, gateway)  # Build the limited rows and their freshness state.
        logger.debug("wan dashboard cached gateway port view completed with %s", result["status"])
        return result  # Return only snapshot data.

    @staticmethod
    def _gateway(rows: object, gateway_id: str) -> dict[str, Any] | None:
        """Return the overview row whose device identifier matches exactly."""
        if not isinstance(rows, list):  # The overview reader returns a row list for a valid snapshot.
            return None  # Treat an unexpected shape as no matching gateway.
        matches = (row for row in rows if isinstance(row, dict) and row.get("device_id") == gateway_id)
        return next(matches, None)  # Use the first exact match from the organization snapshot.

    def _view(self, overview: dict[str, Any], gateway: dict[str, Any]) -> dict[str, Any]:
        """Build the partial detail envelope with the overview's freshness and collection time."""
        if "ports" not in gateway:  # A legacy snapshot row has no retained port rows.
            return self._state("unavailable", "Gateway port data is not in the cached snapshot.")
        ports = CachedGatewayPortRows.shape(gateway["ports"])  # Validate each retained bulk row.
        if ports is None:  # Do not show an incomplete port list as complete.
            return self._state("unavailable", "Gateway port cache data is invalid.")
        notices = (overview.get("notice"), self.LIMITED_NOTICE)  # Keep the stale notice before the scope notice.
        result: dict[str, Any] = {
            "status": "partial",
            "data": {"ports": ports, "peers_by_port": None, "unavailable": list(self.UNAVAILABLE_SECTIONS)},
            "notice": " ".join(text for text in notices if isinstance(text, str) and text),
            "stale": overview.get("status") == "stale" or overview.get("stale") is True,
        }  # A null peer map tells the page that peer paths are unavailable, not empty.
        for key in ("data_source", "collected_at"):  # Copy the snapshot source and its UTC collection time.
            if isinstance(overview.get(key), str):  # A legacy snapshot has no collection time.
                result[key] = overview[key]  # Keep the overview's verified value.
        return result  # Return the limited detail view.

    @staticmethod
    def _state(status: str, notice: str) -> dict[str, Any]:
        """Return an explicit non-data state in the common route envelope."""
        return {"status": status, "data": [], "notice": notice, "stale": False}
