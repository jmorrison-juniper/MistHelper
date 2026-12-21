"""Test selected WAN dashboard CSV exports and spreadsheet safety."""

from __future__ import annotations

import csv
import io
import re

import pytest
from flask import Flask
from flask.testing import FlaskClient

from src.interfaces.portals.wan_dashboard.routes import wan_dashboard_bp


class ExportService:
    """Return synthetic rows for the two dashboard exports."""

    def export_gateways(self, **_filters: object) -> dict[str, object]:
        """Return values that exercise CSV quoting and formula neutralization."""
        return {
            "status": "ok",
            "data": [{"name": "=1+1", "site_name": "Site, North", "status": "up", "model": "M", "wan_port_count": 1}],
        }  # Include formula and delimiter text.

    def export_cached_gateways(self, **filters: object) -> dict[str, object]:
        """Return cached gateway rows without entering the Mist collector path."""
        return self.export_gateways(**filters)  # Reuse the synthetic CSV-safety record.

    def get_hourly_export(self, gateway_id: str, port_id: str, time_range: str) -> dict[str, object]:
        """Return one hourly row with the exact source field names."""
        return {
            "status": "ok",
            "data": {
                "site_name": "=Site",
                "gateway_hostname": gateway_id,
                "hourly": [
                    {
                        "timestamp": 1,
                        "hour_iso": "1970-01-01T00:00:00Z",
                        "rx_bps": None,
                        "max_rx_bps": 2,
                        "tx_bps": 3,
                        "max_tx_bps": 4,
                        "avg_jitter_ms": 5,
                        "avg_latency_ms": 6,
                        "avg_loss_pct": 7,
                    }
                ],
                "range": time_range,
                "port_id": port_id,
            },
        }  # Keep export values synthetic.

    def get_cached_hourly_export(self, gateway_id: str, port_id: str, time_range: str) -> dict[str, object]:
        """Return cached hourly data without entering the Mist collector path."""
        return self.get_hourly_export(gateway_id, port_id, time_range)  # Reuse the synthetic export record.


SNAPSHOT_TIME = "2026-12-19T14:30:00+00:00"  # Synthetic UTC collection time for a verified stale snapshot.
SYNTHETIC_GATEWAY_ROWS: list[dict[str, object]] = [
    {"name": "=1+1", "site_name": "Site, North", "status": "up", "model": "M", "wan_port_count": 1}
]  # Include formula and delimiter text so the stale path proves cell safety too.


class CachedGatewayService(ExportService):
    """Return one configured cache state and record every cache-only export call."""

    def __init__(self, cached_result: dict[str, object]) -> None:
        """Store one synthetic cache state for the next export request."""
        self._cached_result = cached_result  # Hold the cache state that the route must report.
        self.calls: list[str] = []  # Record each service method that the route reaches.

    def export_cached_gateways(self, **_filters: object) -> dict[str, object]:
        """Return the configured cache state without entering the collector path."""
        self.calls.append("export_cached_gateways")  # Prove that the route used the cache-only method.
        return self._cached_result  # Return the synthetic state without change.

    def export_gateways(self, **_filters: object) -> dict[str, object]:
        """Fail if an export route reaches the Mist collector."""
        raise AssertionError("A cache-only export must not call the Mist collector.")  # Stop a collection path.


def build_client(service: object | None = None) -> FlaskClient:
    """Return a local client with the production export routes."""
    app = Flask(__name__)  # Build an isolated application.
    configured = ExportService() if service is None else service  # Default to the synthetic service.
    app.config.update(TESTING=True, WAN_DASHBOARD_SERVICE=configured)  # Inject the synthetic service.
    app.register_blueprint(wan_dashboard_bp)  # Register the production feature routes.
    return app.test_client()  # Use the app without a server or cloud credential.


class TestGatewayExport:
    """Prove that gateway CSV cells remain safe for spreadsheet users."""

    def test_gateway_export_neutralizes_formulas_and_quotes_delimiters(self) -> None:
        """Formula-leading text receives a safe prefix and delimiter text stays quoted."""
        response = build_client().get("/wan-dashboard/api/gateways/export?search=gw")  # Request one filtered export.
        rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))  # Parse the emitted CSV records.

        assert response.status_code == 200  # The selected rows export successfully.
        assert rows[0] == ["gateway", "site", "model", "status", "wan_ports"]  # Keep the stable header order.
        assert rows[1] == ["'=1+1", "Site, North", "M", "up", "1"]  # Neutralize formulas and preserve cells.


class TestHourlyExport:
    """Prove that hourly export keeps the source's twelve columns."""

    def test_hourly_export_has_twelve_columns_and_blank_missing_values(self) -> None:
        """The selected hourly metrics retain the source header and empty cells."""
        response = build_client().get(
            "/wan-dashboard/api/gateways/gw-a/ports/wan0/hourly/export?range=24h"
        )  # Request one gateway port and range.
        rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))  # Parse the emitted CSV.

        assert response.status_code == 200  # The requested range is valid.
        assert len(rows[0]) == 12  # Keep the source's canonical export width.
        assert rows[0] == [
            "site_name",
            "gateway_name",
            "port_id",
            "hour_epoch",
            "hour_iso",
            "rx_avg_bps",
            "rx_peak_bps",
            "tx_avg_bps",
            "tx_peak_bps",
            "jitter_avg_ms",
            "latency_avg_ms",
            "loss_avg_pct",
        ]  # Preserve source column order.
        assert len(rows[1]) == 12  # Keep every data record aligned with the header.
        assert rows[1][0] == "'=Site"  # Neutralize formula-leading Mist text.
        assert rows[1][5] == ""  # Render an absent counter as a blank cell.

    def test_partial_insights_are_not_sent_as_a_current_csv(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A failed insight result remains JSON instead of becoming an empty CSV."""
        service = ExportService()  # Reuse the local response provider.
        monkeypatch.setattr(
            service,
            "get_cached_hourly_export",
            lambda *_args: {
                "status": "partial",
                "data": {"hourly": []},
                "notice": "Mist rate limit reached.",
            },
        )  # Model a response that cannot support a complete export.
        app = Flask(__name__)  # Build an isolated application.
        app.config.update(TESTING=True, WAN_DASHBOARD_SERVICE=service)  # Inject synthetic service data.
        app.register_blueprint(wan_dashboard_bp)  # Register only the production feature routes.

        response = app.test_client().get(
            "/wan-dashboard/api/gateways/gw-a/ports/wan0/hourly/export?range=24h"
        )  # Request the selected hourly output.

        assert response.status_code == 200  # The partial-state JSON remains an API response.
        assert response.mimetype == "application/json"  # Keep a failed export as a JSON response.
        assert response.get_json()["status"] == "partial"  # Preserve the service failure state.


class TestStaleGatewayExport:
    """Prove that a stale cache state exports only as a labeled, complete CSV."""

    def test_verified_stale_snapshot_exports_labeled_csv(self) -> None:
        """A verified stale snapshot keeps the CSV layout and names its state and UTC time."""
        service = CachedGatewayService(
            {
                "status": "stale",
                "data": SYNTHETIC_GATEWAY_ROWS,
                "notice": "Showing the last complete cached data.",
                "stale": True,
                "collected_at": SNAPSHOT_TIME,
            }
        )  # Model a worker snapshot that the service verified and aged.
        response = build_client(service).get("/wan-dashboard/api/gateways/export?search=gw")  # Request the export.
        rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))  # Parse the emitted CSV records.

        assert response.status_code == 200  # A labeled stale file is a download, not an error.
        assert response.mimetype == "text/csv"  # Keep the CSV content type.
        assert response.headers["Content-Disposition"] == (
            "attachment; filename=wan_gateways_stale_snapshot_20261219T143000Z.csv"
        )  # Put the stale state and the UTC snapshot time in the file name.
        assert response.headers["X-WAN-Data-Status"] == "stale"  # Expose the stale state to API clients.
        assert response.headers["X-WAN-Snapshot-Collected-At"] == SNAPSHOT_TIME  # Expose the UTC collection time.
        assert rows[0] == ["gateway", "site", "model", "status", "wan_ports"]  # Keep the source header unchanged.
        assert rows[1] == ["'=1+1", "Site, North", "M", "up", "1"]  # Keep the CSV cell safety rules.
        assert service.calls == ["export_cached_gateways"]  # Prove that the route did not collect data.

    def test_stale_snapshot_time_is_named_in_utc(self) -> None:
        """A timestamp with a local offset names the file and header with the same UTC instant."""
        service = CachedGatewayService(
            {
                "status": "stale",
                "data": SYNTHETIC_GATEWAY_ROWS,
                "notice": "Showing the last complete cached data.",
                "stale": True,
                "collected_at": "2026-12-19T09:30:00-05:00",
            }
        )  # Model the same instant as 14:30 UTC, written with a local offset.
        response = build_client(service).get("/wan-dashboard/api/gateways/export")  # Request the stale export.

        disposition = response.headers["Content-Disposition"]  # Read the UTC file name chosen by the route.

        assert "wan_gateways_stale_snapshot_20261219T143000Z.csv" in disposition  # Check the UTC name.
        assert response.headers["X-WAN-Snapshot-Collected-At"] == SNAPSHOT_TIME  # Use the same UTC instant.

    def test_current_export_keeps_its_export_time_name(self) -> None:
        """A current export keeps the export-time file name and adds no stale headers."""
        response = build_client().get("/wan-dashboard/api/gateways/export")  # Request a current synthetic export.
        disposition = response.headers["Content-Disposition"]  # Read the file name that the route chose.

        assert response.status_code == 200  # A current export still succeeds.
        assert re.fullmatch(
            r"attachment; filename=wan_gateways_\d{8}T\d{6}Z\.csv", disposition
        )  # Require the complete header and its export-time file name.
        assert "stale" not in disposition  # Do not label a current export as stale.
        assert "X-WAN-Data-Status" not in response.headers  # Add stale headers only to a stale export.

    @pytest.mark.parametrize("collected_at", [None, "", "not-a-time", "2026-12-19T14:30:00"])
    def test_stale_snapshot_without_verified_utc_time_stays_json(self, collected_at: str | None) -> None:
        """A stale snapshot needs a readable UTC time before its rows can become a labeled file."""
        service = CachedGatewayService(
            {
                "status": "stale",
                "data": SYNTHETIC_GATEWAY_ROWS,
                "notice": "Showing the last complete cached data.",
                "stale": True,
                "collected_at": collected_at,
            }
        )  # Model a missing, empty, malformed, or timezone-naive collection time.
        response = build_client(service).get("/wan-dashboard/api/gateways/export")  # Request the export.

        assert response.status_code == 200  # The stale state remains an explicit API response.
        assert response.mimetype == "application/json"  # Do not write a file without a verified time.
        assert response.get_json()["status"] == "stale"  # Preserve the stale state for the caller.
        assert "Content-Disposition" not in response.headers  # Do not name a file from an unverified time.

    @pytest.mark.parametrize(
        ("cached_result", "status_code"),
        [
            # An expired snapshot reaches the route as unavailable from the service age gate.
            ({"status": "unavailable", "data": [], "notice": "The cached overview is outside its age limit."}, 503),
            ({"status": "error", "data": [], "notice": "The active organization is unavailable."}, 502),
            # A partial snapshot never becomes a file, even when it has a collection time.
            ({"status": "partial", "data": SYNTHETIC_GATEWAY_ROWS, "collected_at": SNAPSHOT_TIME}, 200),
            # A stale value that is not a row list cannot form a complete table.
            ({"status": "stale", "data": {"gateway": "gw-a"}, "stale": True, "collected_at": SNAPSHOT_TIME}, 200),
        ],
    )
    def test_states_without_a_complete_stale_table_stay_json(
        self, cached_result: dict[str, object], status_code: int
    ) -> None:
        """Unavailable, partial, error, and malformed states keep the explicit JSON response."""
        response = build_client(CachedGatewayService(cached_result)).get("/wan-dashboard/api/gateways/export")

        assert response.status_code == status_code  # Keep the service state mapped to its HTTP status.
        assert response.mimetype == "application/json"  # Do not send a failed or partial state as a file.
        assert response.get_json()["status"] == cached_result["status"]  # Preserve the explicit state.
        assert "Content-Disposition" not in response.headers  # Do not attach a file for these states.
