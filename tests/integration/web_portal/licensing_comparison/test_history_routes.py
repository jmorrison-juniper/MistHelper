"""Verify the license history portal routes with synthetic Mist responses and no network."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import mistapi.api.v1.msps.orgs as msp_orgs_sdk
import mistapi.api.v1.orgs.licenses as licenses_sdk
import pytest
from flask import Flask
from jinja2 import ChoiceLoader, FileSystemLoader

import src.interfaces.portals.licensing_comparison.api as licensing_api
from src.interfaces.portals.licensing_comparison import licensing_comparison_bp

ORG_A = "11111111-1111-1111-1111-111111111111"  # Organization that discovery returns.
ORG_B = "22222222-2222-2222-2222-222222222222"  # Second organization that discovery returns.


def _ok(data: Any) -> SimpleNamespace:
    """Build a successful SDK-shaped response."""
    return SimpleNamespace(status_code=200, data=data, next=None)


@pytest.fixture
def mist_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Serve two accessible organizations and record every license read by organization ID."""
    calls: list[str] = []  # Each license read appends its organization ID.
    monkeypatch.setattr(licensing_api.RateLimitingUtils, "get_rate_limited_delay", lambda *_a: (None, 0.0))  # No waits.
    monkeypatch.setattr(
        licensing_api.self_api, "getSelf", lambda _s: _ok({"privileges": [{"scope": "msp", "msp_id": "msp-1"}]})
    )
    monkeypatch.setattr(
        msp_orgs_sdk,
        "listMspOrgs",
        lambda _s, _m: SimpleNamespace(
            status_code=200,
            data=[{"id": ORG_A, "name": "Alpha"}, {"id": ORG_B, "name": "Beta"}],
            next=None,
            headers={"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": "2"},  # One complete two-row page.
        ),
    )  # Discovery result for the portal.

    def summary(_session: object, org_id: str) -> SimpleNamespace:
        """Record the summary read and return a small valid root."""
        calls.append(org_id)  # Count the license request for this organization.
        return _ok({"licenses": [{"id": "s", "order_id": "ORD-1"}], "entitled": {}, "summary": {}})

    monkeypatch.setattr(licenses_sdk, "getOrgLicensesSummary", summary)
    monkeypatch.setattr(licenses_sdk, "getOrgLicensesBySite", lambda _s, org_id: (calls.append(org_id), _ok([]))[1])
    return calls


@pytest.fixture
def history_client(tmp_path: Path) -> Any:
    """Return a test client for the licensing blueprint with a temporary data directory."""
    portal_root = Path(licensing_api.__file__).resolve().parents[4] / "web_portal"  # Shared shell templates.
    app = Flask(__name__, static_folder=str(portal_root / "static"), static_url_path="/static")  # Real static files.
    app.jinja_loader = ChoiceLoader([FileSystemLoader(portal_root / "templates")])  # Shell base template.
    app.config.update(
        TESTING=True,
        SECRET_KEY="license-history-test-key",
        MISTHELPER_LICENSING_CREDENTIAL_MODE="shared_environment",
        APISESSION=object(),
        ORG_ID=None,
        ORG_NAME=None,
        DATA_DIR=str(tmp_path),
        PORTAL={"title": "MistHelper", "theme": "magenta", "accent_color": "#E20074", "logo_url": "/x.svg"},
    )  # Keep every write inside the temporary directory.
    app.jinja_env.globals["csrf_token"] = lambda: "test-token"  # Supply the form token used by the base template.
    app.register_blueprint(licensing_comparison_bp)  # Register only the feature routes.
    for endpoint, path in (
        ("dashboard.dashboard", "/"),
        ("data.data_browser", "/data"),
        ("operations.operations_page", "/operations"),
        ("maps.maps_page", "/maps"),
        ("websockets.page", "/websockets"),
    ):
        app.add_url_rule(path, endpoint, lambda: "Synthetic shell destination")  # Targets the shell navigation links.
    return app.test_client()


class TestHistoryPage:
    """Render the selector page with its stable test hooks."""

    def test_page_renders_with_stable_test_ids(self, history_client: Any) -> None:
        """The page loads and names each control that the browser test uses."""
        response = history_client.get("/license-history")
        body = response.get_data(as_text=True)
        assert response.status_code == 200
        assert 'data-testid="history-export-button"' in body  # Export control exists.
        assert 'data-testid="history-organization-list"' in body  # Selector container exists.

    def test_page_reports_missing_session_with_503(self, history_client: Any) -> None:
        """Without a Mist session the page explains the problem and does not load organizations."""
        history_client.application.config["APISESSION"] = None
        response = history_client.get("/license-history")
        assert response.status_code == 503


class TestHistoryExport:
    """Run the export through HTTP and prove the selection rules hold at the boundary."""

    def test_full_export_writes_all_three_formats(
        self, history_client: Any, mist_calls: list[str], tmp_path: Path
    ) -> None:
        """An empty selection body means every organization, written in three formats."""
        response = history_client.post("/api/license-history/export", json={})
        body = response.get_json()
        assert response.status_code == 200
        assert body["organization_count"] == 2
        assert {entry["format"] for entry in body["files"]} == {"json", "yaml", "csv"}
        assert all((tmp_path / entry["filename"]).is_file() for entry in body["files"])

    def test_deselected_organization_gets_no_license_request(self, history_client: Any, mist_calls: list[str]) -> None:
        """A selection with one organization reads only that organization."""
        response = history_client.post("/api/license-history/export", json={"organization_ids": [ORG_A]})
        assert response.status_code == 200
        assert set(mist_calls) == {ORG_A}  # Organization B received no request.

    def test_empty_selection_is_refused_before_any_read(self, history_client: Any, mist_calls: list[str]) -> None:
        """An explicit empty list returns 400 and makes no license request."""
        response = history_client.post("/api/license-history/export", json={"organization_ids": []})
        assert response.status_code == 400
        assert mist_calls == []

    def test_unknown_organization_is_refused_with_403(self, history_client: Any, mist_calls: list[str]) -> None:
        """An ID that discovery did not return returns 403 and makes no license request."""
        response = history_client.post("/api/license-history/export", json={"organization_ids": ["99999999-9999"]})
        assert response.status_code == 403
        assert mist_calls == []

    def test_non_object_body_is_refused(self, history_client: Any, mist_calls: list[str]) -> None:
        """A JSON list instead of an object returns 400."""
        response = history_client.post("/api/license-history/export", json=["x"])
        assert response.status_code == 400
        assert mist_calls == []


class TestHistoryDownload:
    """Serve only files that the export created."""

    def test_generated_file_downloads_as_attachment(
        self, history_client: Any, mist_calls: list[str], tmp_path: Path
    ) -> None:
        """A file from an export downloads with its own media type."""
        body = history_client.post("/api/license-history/export", json={"formats": ["csv"]}).get_json()
        url = body["files"][0]["url"]
        response = history_client.get(url)
        assert response.status_code == 200
        assert response.mimetype == "text/csv"
        assert "attachment" in response.headers["Content-Disposition"]

    @pytest.mark.parametrize("name", ["config.json", "mist_org_license_history_x.json"])
    def test_other_names_return_404(self, history_client: Any, tmp_path: Path, name: str) -> None:
        """A name outside the generated pattern is not served, even when the file exists."""
        (tmp_path / name).write_text("{}", encoding="utf-8")  # A real file that the export did not create.
        assert history_client.get(f"/api/license-history/download/{name}").status_code == 404
