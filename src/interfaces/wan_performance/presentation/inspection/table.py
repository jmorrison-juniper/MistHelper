"""Filter authorized cached identities without changing history selection or metric meaning."""

import csv
import io
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from flask import Response, abort, request, url_for

from src.interfaces.wan_performance.collection.snapshot_records import SnapshotRecords
from src.interfaces.wan_performance.domain.identity import GatewayIdentity, PeerPathIdentity, SiteIdentity
from src.interfaces.wan_performance.domain.measurement import HourlyMeasurement

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TableOptions:
    """Keep independently defined lexical ordering and bounded page controls explicit."""

    query: str = ""
    sort: str = "site_id"
    descending: bool = False
    page: int = 1

    @classmethod
    def parse(cls, arguments: Mapping[str, str]) -> TableOptions:
        """Reject invalid table controls instead of changing their meaning silently."""
        query, sort = arguments.get("q", ""), arguments.get("sort", "site_id")
        direction, page = arguments.get("direction", "asc"), arguments.get("page", "1")
        if len(query) > 128 or any(not character.isprintable() for character in query):
            raise ValueError("The identity filter must use at most 128 printable characters.")
        if sort not in {"site_id", "gateway_id", "port_name", "peer_mac"} or direction not in {"asc", "desc"}:
            raise ValueError("Use a displayed identity column and an ascending or descending lexical order.")
        if not page.isascii() or not page.isdecimal() or len(page) > 6 or int(page) < 1:
            raise ValueError("The table page must be an integer from 1 through 999999.")
        return cls(query, sort, direction == "desc", int(page))

    def url(self, **changes: str | int) -> str:
        """Preserve the complete route and query scope when changing table controls."""
        allowed = {
            "gateway_id",
            "site_id",
            "path_key",
            "q",
            "sort",
            "direction",
            "page",
            "download",
            "window",
            "observation_threshold",
            "rank_source",
            "rank_metric",
            "rank_direction",
        }
        arguments = {name: value for name, value in request.args.items() if name in allowed}
        arguments.update(request.view_args or {})
        arguments.update({name: str(value) for name, value in changes.items()})
        return url_for(request.endpoint or "wan_performance.live.overview", _external=False, **arguments)

    @classmethod
    def from_request(cls) -> TableOptions:
        """Report invalid controls as client errors before reading any cache or history."""
        try:
            return cls.parse(request.args)
        except ValueError as failure:
            logger.error("Rejected WAN table controls: %s", failure)
            abort(400, description=str(failure))


@dataclass(frozen=True)
class RecordTable:
    """Keep the full scoped selection separate from a ten-row display page."""

    options: TableOptions
    matching: tuple[HourlyMeasurement, ...]

    @classmethod
    def build(cls, records: tuple[HourlyMeasurement, ...], options: TableOptions) -> RecordTable:
        """Filter identity text and sort with the complete identity as a tie key."""
        logger.info("Filter and order %s authorized cached WAN observations.", len(records))
        matching = tuple(record for record in records if cls.matches(record, options.query))
        ordered = tuple(
            sorted(
                matching,
                key=lambda record: (
                    record.identity.to_dict().get(options.sort, "").casefold(),
                    record.identity.natural_key,
                ),
                reverse=options.descending,
            )
        )
        logger.debug("Selected %s matching cached WAN observations.", len(ordered))
        return cls(options, ordered)

    @staticmethod
    def matches(record: HourlyMeasurement, query: str) -> bool:
        """Search displayed identifiers and the path key without interpreting metric values."""
        values = record.identity.to_dict()
        fields = ("site_id", "gateway_id", "port_name", "peer_mac", "tunnel_identity")
        return any(query.casefold() in values.get(field, "").casefold() for field in fields)

    @property
    def rows(self) -> tuple[HourlyMeasurement, ...]:
        """Return at most ten records without changing the underlying selection."""
        start = (self.options.page - 1) * 10
        return self.matching[start : start + 10]

    @property
    def pages(self) -> int:
        """Report one empty page when the filter has no matches."""
        return max(1, (len(self.matching) + 9) // 10)

    def export(self, error: str | None) -> Response | None:
        """Reject invalid pages and export only a successfully read cached selection."""
        if self.options.page > self.pages:
            abort(400, description="The table page exceeds the matching cached observations.")
        if request.args.get("download") != "csv":
            return None
        if error:
            abort(503, description="The cached export is unavailable.")
        return CachedCsv.response(self.matching)


class CachedCsv:
    """Export explicit cached observations, never a new API query or historical backfill."""

    IDENTITY = ("org_id", "site_id", "gateway_id", "port_name", "peer_mac", "peer_port_id", "tunnel_identity")
    HEADER = (
        *IDENTITY,
        "observation_hour_utc",
        "collected_at_utc",
        "provenance",
        "metric",
        "value",
        "unit",
        "missing_reason",
    )

    @classmethod
    def response(cls, records: tuple[HourlyMeasurement, ...]) -> Response:
        """Serialize every filtered cached record, including explicit missing-value reasons."""
        logger.info("Export %s authorized cached WAN observations as CSV.", len(records))
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(cls.HEADER)
        for record in records:
            cls.write(output, record)
        logger.debug("Serialized %s authorized cached WAN observations.", len(records))
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="cached-wan-observations.csv"',
                "Cache-Control": "no-store",
            },
        )

    @classmethod
    def write(cls, output: io.StringIO, record: HourlyMeasurement) -> None:
        """Write whitelisted fields only, with one row per metric."""
        identity = record.identity.to_dict()
        context = [identity.get(field, "") for field in cls.IDENTITY]
        context += [record.hour_start_utc.isoformat(), record.collected_at_utc.isoformat(), record.provenance]
        for name, metric in sorted(record.metrics.items()):
            values = [*context, name, metric.value, metric.unit, metric.missing_reason]
            csv.writer(output).writerow([cls.cell(value) for value in values])

    @staticmethod
    def cell(value: str | float | None) -> str | float:
        """Preserve missing cells and neutralize spreadsheet formulas in text fields."""
        if value is None:
            return ""
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value


@dataclass(frozen=True)
class GatewayStatistics:
    """Display documented discovery metadata without creating historical measurements."""

    rows: tuple[tuple[str, str], ...]

    @classmethod
    def build(
        cls, snapshot: Mapping[str, object] | None, org_id: str, filters: dict[str, str] | None
    ) -> GatewayStatistics | None:
        """Select exact cached identity and keep each missing statistic explicit."""
        if not filters:
            return None
        target = GatewayIdentity(SiteIdentity(org_id, filters["site_id"]), filters["gateway_id"])
        logger.info("Read cached gateway discovery fields for %s.", target.natural_key)
        device = cls._device(snapshot, target)
        fields = (
            ("Reported CPU usage", "cpu_stat", "usage", "%"),
            ("Reported memory usage", "memory_stat", "usage", "%"),
            ("Reported device uptime", None, "uptime", "seconds"),
            ("Gateway last observed", None, "last_seen", "epoch seconds"),
        )
        if device is None:
            missing = "Unavailable: no matching cached gateway discovery."
            logger.debug("No cached gateway discovery fields for %s.", target.natural_key)
            return cls(tuple((field[0], missing) for field in fields))
        rows = tuple((label, cls._metric(device, group, name, unit)) for label, group, name, unit in fields)
        logger.debug("Built %s cached gateway discovery rows.", len(rows))
        return cls(rows)

    @staticmethod
    def _device(snapshot: Mapping[str, object] | None, target: GatewayIdentity) -> Mapping[str, object] | None:
        """Refuse another tenant, synthetic origin, or foreign gateway metadata."""
        context = target.natural_key
        if snapshot is None:
            return None
        if (snapshot.get("org_id"), snapshot.get("provenance")) != (target.site.org_id, "live"):
            logger.error("Cached gateway discovery origin does not match %s.", context)
            return None
        insights = snapshot.get("insights")
        if not isinstance(insights, Mapping):
            level = logging.DEBUG if insights is None else logging.ERROR
            logger.log(level, "No valid gateway discovery for %s.", context)
            return None
        device = insights.get("gateway")
        if (
            not isinstance(device, Mapping)
            or tuple(device.get(field) for field in ("org_id", "site_id", "mac")) != context
            or device.get("type") != "gateway"
        ):
            level = logging.DEBUG if device is None else logging.ERROR
            logger.log(level, "No matching gateway discovery for %s.", context)
            return None
        return device

    @staticmethod
    def _metric(device: Mapping[str, object], group: str | None, name: str, unit: str) -> str:
        """Keep exact reported values and distinguish observation time from sampling."""
        context = tuple(device.get(field) for field in ("org_id", "site_id", "mac"))
        source = device.get(group) if group else device
        if source is not None and not isinstance(source, Mapping):
            logger.error("Invalid cached gateway statistic %s.%s for %s.", group, name, context)
            return "Unavailable: invalid cached gateway statistic."
        value = source.get(name) if isinstance(source, Mapping) else None
        if value is None:
            return "Unavailable: the cached gateway discovery has no value."
        number = GatewayStatistics._number(value)
        if number is None:
            logger.error("Invalid cached gateway statistic %s.%s for %s.", group, name, context)
            return "Unavailable: invalid cached gateway statistic."
        if name != "last_seen":
            return f"{number} {unit}"
        try:
            instant = datetime.fromtimestamp(number, UTC)
        except (OverflowError, OSError, ValueError):
            logger.error("Invalid cached gateway observation time for %s.", context)
            return "Unavailable: invalid cached gateway observation time."
        return f"{instant.isoformat()} ({number} epoch seconds)"

    @staticmethod
    def _number(value: object) -> int | float | None:
        """Reject invalid statistics without rounding or inventing an upper bound."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            return value if math.isfinite(value) and value >= 0 else None
        except OverflowError:
            return None


@dataclass(frozen=True)
class PortDetailRow:
    """Hold one cached WAN port with its configured fields, last-known rates, and VPN path count."""

    port_name: str
    configuration: tuple[tuple[str, str], ...]
    receive: str
    transmit: str
    paths: str


@dataclass(frozen=True)
class PortDetails:
    """Show cached port configuration and complete VPN path counts without any Mist request."""

    rows: tuple[PortDetailRow, ...] = ()
    message: str | None = None

    @classmethod
    def build(cls, snapshot: dict[str, Any] | None, org_id: str, filters: dict[str, str] | None) -> PortDetails | None:
        """Select exact cached gateway ports and keep each missing field explicit."""
        if not filters:  # Only the selected gateway page shows port details.
            return None  # Leave the other pages unchanged.
        site = SiteIdentity(org_id, filters["site_id"])  # Scope the gateway to the selected site.
        target = GatewayIdentity(site, filters["gateway_id"])  # Scope to one gateway in that site.
        logger.info("Read cached WAN port details for %s.", target.natural_key)  # Log before the cache read.
        if snapshot is None or not cls._is_live_for(snapshot, org_id):  # Refuse absent or foreign data.
            logger.debug("No live cached WAN snapshot supplies port details.")  # Explain the empty result.
            return cls(message="No cached WAN port rows are available for this gateway.")  # Keep the page explicit.
        ports = cls._ports(snapshot, target)  # Select the cached rows for this gateway only.
        if not ports:  # A gateway with no cached ports needs an explicit empty state.
            return cls(message="No cached WAN ports match this gateway.")  # Name the empty result.
        counts, partial = cls._path_counts(snapshot, org_id)  # Count complete VPN paths for each local port.
        scope = (target.site.site_id, target.gateway_id)  # Name the selected gateway in each path key.
        rows = tuple(  # Build one row for each selected cached port.
            cls._row(name, port, counts.get((*scope, name), 0), partial) for name, port in ports
        )
        logger.debug("Built %d cached WAN port detail rows.", len(rows))  # Report the row count after the build.
        return cls(rows=rows)  # Return the rows for rendering.

    @staticmethod
    def _is_live_for(snapshot: dict[str, Any], org_id: str) -> bool:
        """Accept only a live cache whose tenant matches the selected organization."""
        origin = (snapshot.get("org_id"), snapshot.get("provenance"))  # Read the tenant and provenance together.
        return origin == (org_id, "live")  # Accept only a live cache for this tenant.

    @staticmethod
    def _ports(snapshot: dict[str, Any], target: GatewayIdentity) -> list[tuple[str, dict[str, Any]]]:
        """Keep exact cached port rows for one organization, site, and gateway MAC."""
        raw_ports = snapshot.get("ports")  # Read the cached port list without assuming its shape.
        if not isinstance(raw_ports, list):  # A missing or malformed list supplies no rows.
            logger.error("The cached WAN port list is invalid for port details.")  # Record the invalid cache shape.
            return []  # Show no rows instead of guessing.
        scope = (target.site.org_id, target.site.site_id, target.gateway_id)  # The exact gateway scope.
        selected: list[tuple[str, dict[str, Any]]] = []  # Collect each cached row that matches the scope.
        for row in raw_ports:  # Check each cached port row once.
            if not isinstance(row, dict):  # Skip a malformed row without changing the other rows.
                continue  # Keep checking the remaining rows.
            if tuple(row.get(field) for field in ("org_id", "site_id", "mac")) != scope:  # Refuse another gateway.
                continue  # Keep only rows for the selected gateway.
            port_name = row.get("port_id")  # Read the exact local port name.
            if isinstance(port_name, str) and port_name.strip():  # Keep only a named port.
                selected.append((port_name, row))  # Retain the exact name and its row.
        return sorted(selected, key=lambda item: item[0])  # Keep a stable lexical order for display.

    @staticmethod
    def _path_counts(snapshot: dict[str, Any], org_id: str) -> tuple[dict[tuple[str, str, str], int], bool]:
        """Count distinct complete VPN paths for each gateway port without guessing incomplete rows."""
        complete_rows, _excluded = SnapshotRecords.partition_peers(snapshot)  # Keep only complete peer paths.
        paths: dict[tuple[str, str, str], set[tuple[str, ...]]] = {}  # Keep each distinct path once for each port.
        for row in complete_rows:  # Process each complete peer row once.
            identity = PeerPathIdentity.from_stats_row(row, org_id)  # Build the verified path identity from the row.
            gateway = identity.gateway  # The gateway that carries this peer path.
            key = (gateway.site.site_id, gateway.gateway_id, identity.port_name)  # Key by the local port.
            paths.setdefault(key, set()).add(identity.natural_key)  # Count the path identity once.
        counts = {key: len(values) for key, values in paths.items()}  # Convert each set of paths into a count.
        return counts, bool(snapshot.get("peers_partial"))  # Report whether the peer snapshot is partial.

    @classmethod
    def _row(cls, name: str, port: dict[str, Any], count: int, partial: bool) -> PortDetailRow:
        """Render one cached port with each missing or invalid field named as unknown."""
        return PortDetailRow(
            port_name=name,  # Keep the exact cached port name.
            configuration=(  # Show configured fields in one fixed order.
                ("Speed", cls._speed(port.get("speed"))),  # The documented port speed is a positive whole Mbps value.
                ("Duplex", cls._duplex(port.get("full_duplex"))),  # The documented duplex value is a boolean.
                ("Port usage", cls._text(port.get("port_usage"), "port usage")),  # The reported usage is profile text.
                ("Disabled", cls._flag(port.get("disabled"), "disabled")),  # The disabled state is a boolean.
                ("Unconfigured", cls._flag(port.get("unconfigured"), "unconfigured")),  # Documented boolean state.
                ("Port MAC", cls._text(port.get("port_mac"), "port MAC")),  # The reported interface address is text.
            ),
            receive=cls._rate(port.get("rx_bps")),  # Last-known receive rate in bit/s.
            transmit=cls._rate(port.get("tx_bps")),  # Last-known transmit rate in bit/s.
            paths=cls._paths(count, partial),  # Complete VPN path count with its partial-snapshot caveat.
        )

    @staticmethod
    def _speed(value: object) -> str:
        """Show a positive whole Mbps port speed and never invent one."""
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:  # Reject booleans, text, and zero.
            return "Unknown: the cached port row has no valid speed."  # Name the missing speed.
        return f"{value} Mbps"  # The documented port speed uses Mbps.

    @staticmethod
    def _duplex(value: object) -> str:
        """Show the duplex state only when the cached value is boolean."""
        if not isinstance(value, bool):  # Text and missing values do not name a duplex state.
            return "Unknown: the cached port row has no duplex value."  # Name the missing duplex value.
        return "Full duplex" if value else "Half duplex"  # True means full duplex in the documented schema.

    @staticmethod
    def _flag(value: object, label: str) -> str:
        """Show a yes or no state only when the cached value is boolean."""
        if not isinstance(value, bool):  # Keep a missing or invalid flag unknown.
            return f"Unknown: the cached port row has no {label} value."  # Name the missing flag.
        return "Yes" if value else "No"  # Map the documented boolean to plain words.

    @staticmethod
    def _text(value: object, label: str) -> str:
        """Show reported text exactly and keep an empty value unknown."""
        if not isinstance(value, str) or not value.strip():  # Empty and non-text values are unknown.
            return f"Unknown: the cached port row has no {label}."  # Name the missing text.
        return value  # Keep the exact reported text.

    @classmethod
    def _rate(cls, value: object) -> str:
        """Show a finite last-known bit rate without rounding or inferring availability."""
        number = cls._finite(value)  # Reject text, booleans, null, negatives, and non-finite values.
        if number is None:  # An invalid rate has no displayable value.
            return "Unknown: the cached port row has no valid last-known rate."  # Name the unknown rate.
        return f"{number} bit/s (last known)"  # Keep the exact reported number with its unit.

    @staticmethod
    def _finite(value: object) -> int | float | None:
        """Return a non-negative finite number, or None for every other value."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):  # Reject booleans and non-numbers.
            return None  # The value does not name a number.
        try:  # Very large integers cannot always pass the finite check.
            return value if math.isfinite(value) and value >= 0 else None  # Keep only finite non-negative values.
        except OverflowError:  # Reject an integer that cannot be checked as a finite float.
            return None  # The value has no displayable number.

    @staticmethod
    def _paths(count: int, partial: bool) -> str:
        """Count complete cached paths and warn when the peer snapshot is partial."""
        text = f"{count} complete VPN path(s) in the cache."  # Count only rows with a complete path identity.
        if partial:  # A partial peer snapshot can hide paths, so the count is a lower bound.
            return f"{text} The peer snapshot is partial, so this count may be low."  # Say the count may be low.
        return text  # A complete peer snapshot supports the count as shown.
