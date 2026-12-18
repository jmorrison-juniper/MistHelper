"""Verify licensing authentication before any shared credential access."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Any

import pytest
from flask import Flask
from jinja2 import DictLoader

from src.interfaces.portals.licensing_comparison import api as licensing_api
from src.interfaces.portals.licensing_comparison import licensing_comparison_bp
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import RUNTIME_KEY
from src.mist.access.auth.operator.sessions.browser_attempts.identity import BrowserIdentity, cookie_name_for_port
from src.mist.access.auth.operator.sessions.session_store import OPERATOR_SESSIONS_MAX, SESSION_COOKIE_NAME

OPERATOR_SESSION_COOKIE_NAME = cookie_name_for_port(8055, SESSION_COOKIE_NAME)  # Fixture portal listens on port 8055


@pytest.fixture
def operator_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Render the real feature with a shell template and forbidden shared credentials."""
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY="synthetic-operator-route-key",
        DATA_DIR=str(tmp_path),
        MISTHELPER_LICENSING_CREDENTIAL_MODE="operator",
        WEB_CONCURRENCY=1,
        PORTAL={"title": "MistHelper", "web_port": 8055},  # Trusted port, as the portal loader provides it
    )
    app.jinja_loader = DictLoader({"base.html": "{% block content %}{% endblock %}"})
    app.jinja_env.globals["csrf_token"] = lambda: "synthetic-token"
    original_get = app.config.get

    def guarded_get(key: str, default: Any = None) -> Any:
        """Fail on a credential fallback even when no SDK call follows."""
        if key in ("APISESSION", "ORG_ID", "ORG_NAME"):
            pytest.fail(f"Operator mode read shared setting {key}.")
        return original_get(key, default)

    monkeypatch.setattr(app.config, "get", guarded_get)
    app.register_blueprint(licensing_comparison_bp)
    runtime = app.extensions[RUNTIME_KEY]  # Operator mode starts one sweep thread for this app
    try:  # Stop the sweep and release the job executor when this test ends
        yield app.test_client()
    finally:
        runtime.close()  # Idempotent, so a test that closes it again is safe


def test_operator_registration_starts_one_sweep_thread_and_close_stops_it(operator_client: Any) -> None:
    """Operator mode runs one expiry sweep thread for the app, and closing the runtime stops it."""
    runtime = operator_client.application.extensions[RUNTIME_KEY]
    assert runtime.maintenance is not None and runtime.maintenance.is_running is True  # One live sweep
    runtime.close()  # Shutdown ends the sweep and releases the job executor
    assert runtime.maintenance.is_running is False  # No thread left behind
    runtime.close()  # A repeated close does nothing


def test_successful_worker_close_releases_its_browser_retention_slot(
    operator_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A closed session releases one browser slot, while the other held tokens remain intact."""
    runtime = operator_client.application.extensions[RUNTIME_KEY]  # The registered operator runtime
    attempts = runtime.attempts  # The same table the sign-in routes use
    bridge = runtime.bridge  # The service that closes the worker session
    assert attempts is not None and bridge is not None  # Operator mode creates both objects together
    reads: list[str] = []  # Synthetic SDK reads only
    SyntheticLicensingWorker.configure(monkeypatch, reads)  # Prevent every live API call
    monkeypatch.setattr(
        bridge.service,
        "_worker_factory",
        lambda identifier, email, directory: SyntheticLicensingWorker(identifier, email, directory),
    )  # Use an in-process synthetic worker
    opened = bridge.service.open("first@example.invalid", "synthetic-password", "api.mist.com")  # Open one session
    assert opened.ok and isinstance(opened.token, str)  # The synthetic identity passed the real verification path
    browser = BrowserIdentity.new_token()  # Fill one browser's production retention bound

    def retain(token: str) -> None:
        """Store one synthetic session token as a completed sign-in would."""
        attempt = attempts.begin(browser)  # Start one browser-bound attempt
        assert attempt is not None  # The attempt table has capacity
        assert attempt.record_session(attempts, token) is True  # Retain this session token
        attempts.end(attempt)  # The reply was completed

    for number in range(OPERATOR_SESSIONS_MAX - 1):  # Leave one slot for the live service session
        retain(f"synthetic-session-{number}")  # Fill the available slots with non-store tokens
    retain(opened.token)  # The last slot belongs to the real service session
    full = attempts.begin(browser)  # A new sign-in reaches the per-browser bound
    assert full is not None and full.record_session(attempts, "synthetic-session-overflow") is False
    attempts.end(full)  # The refused attempt ends without a token
    bridge.service.close(opened.token)  # Successful cleanup calls the shared retention hook
    recovered = attempts.begin(browser)  # Another sign-in can use the released slot
    assert recovered is not None and recovered.record_session(attempts, "synthetic-session-recovered") is True
    attempts.end(recovered)  # The synthetic reply completes
    attempts.cancel(browser)  # Remove the test tokens from the in-memory table


class TestSignedOutRoutes:
    """Keep the original fail-closed route contracts independent of authenticated fixtures."""

    @pytest.mark.parametrize("path", ["/license-history", "/license-comparison", "/operator/sign-in"])
    def test_signed_out_page_is_available_without_shared_credentials(self, operator_client: Any, path: str) -> None:
        """A browser can reach the sign-in form before a Mist session exists."""
        response = operator_client.get(path)
        assert response.status_code == 200
        assert 'data-state="signed_out"' in response.get_data(as_text=True)
        assert response.headers["Cache-Control"] == "no-store"

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/license-comparison/organizations"),
            ("GET", "/api/license-history/organizations"),
            ("POST", "/api/license-comparison"),
            ("POST", "/api/license-comparison/export"),
            ("POST", "/api/license-history/export"),
            ("GET", "/api/license-history/export-jobs/" + "a" * 32),
            ("GET", "/api/license-history/download/mist_org_license_history_20261217T000000Z_12345678.json"),
        ],
    )
    def test_signed_out_api_refuses_before_shared_credentials(
        self, operator_client: Any, method: str, path: str
    ) -> None:
        """No license API or download can use the environment after logout."""
        response = operator_client.open(path, method=method, json={} if method == "POST" else None)
        assert response.status_code == 401
        assert response.get_json()["reason"] in ("session_not_found", "session_expired")
        assert response.headers["Cache-Control"] == "no-store"

    def test_signed_out_state_contains_no_account_identity(self, operator_client: Any) -> None:
        """The state endpoint advertises the required account source without account data."""
        response = operator_client.get("/license-history/state")
        assert response.status_code == 200
        body = response.get_json()
        assert body["mode"] == "operator"
        assert body["state"] == "signed_out"
        assert body.get("account_email") is None
        assert body["data_source"] == "operator_session"
        assert response.headers["Cache-Control"] == "no-store"


class SyntheticLicensingWorker:
    """Run the real licensing commands against mocked SDK responses, without a child process."""

    def __init__(self, identifier: str, email: str, directory: Path) -> None:
        """Keep isolated worker state and a controllable post-write boundary."""
        self.session_id, self.email, self.export_directory = identifier, email, directory
        self.written, self.finish = Event(), Event()
        self.finish.set()

    def request(self, _identifier: str, message: dict[str, Any], _timeout: float | None = None) -> dict[str, Any]:
        """Verify parent routing while retaining the real selection, collection, and writers."""
        from src.mist.access.auth.operator.worker.licensing import LicensingCommands

        if message["op"] == "login":
            return {
                "ok": True,
                "identity": {"mist_user_id": self.email, "email": self.email, "org_roles": {}, "msp_operator": True},
            }
        result = LicensingCommands(self.email, self.export_directory).run(message["command"], message["payload"])
        if message["command"] == "history_export":
            self.written.set()
            self.finish.wait(5)
        return result

    def close(self) -> None:
        """Release a synthetic export when logout stops its worker."""
        self.finish.set()

    @staticmethod
    def configure(monkeypatch: pytest.MonkeyPatch, reads: list[str]) -> None:
        """Mock the SDK boundary, not the licensing services that the routes exercise."""

        def response(data: object) -> SimpleNamespace:
            """Return the SDK response attributes used by the real requester, with paging evidence for a list."""
            total = len(data) if isinstance(data, list) else 0  # A non-list body has no page to count.
            paging = {"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": str(total)}  # One complete page.
            return SimpleNamespace(status_code=200, data=data, next=None, headers=paging)

        choices = {
            "first@example.invalid": [
                {"id": "00000000-0000-0000-0000-000000000001", "name": "First"},
                {"id": "00000000-0000-0000-0000-000000000003", "name": "Excluded"},
            ],
            "second@example.invalid": [{"id": "00000000-0000-0000-0000-000000000002", "name": "Second"}],
        }

        def summary(_session: object, org_id: str) -> Any:
            """Record every licensing read so exclusions can be verified."""
            reads.append(org_id)
            return response({"licenses": [], "amendments": [], "summary": {"SUB-MAN": 1}})

        monkeypatch.setattr(
            licensing_api.self_api,
            "getSelf",
            lambda _session: response({"privileges": [{"scope": "msp", "msp_id": "msp"}]}),
        )
        monkeypatch.setattr(
            licensing_api.msp_orgs_api, "listMspOrgs", lambda session, *_args, **_kwargs: response(choices[session])
        )
        monkeypatch.setattr(licensing_api.licenses_api, "getOrgLicensesSummary", summary)
        monkeypatch.setattr(licensing_api.licenses_api, "getOrgLicensesBySite", lambda *_args, **_kwargs: response([]))
        monkeypatch.setattr(licensing_api.RateLimitingUtils, "get_rate_limited_delay", lambda *_args: (None, 0.0))


@pytest.fixture
def operator_browsers(operator_client: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Open two real session-store entries with independent synthetic SDK workers."""
    app = operator_client.application
    runtime = app.extensions[RUNTIME_KEY]
    reads: list[str] = []
    workers: dict[str, SyntheticLicensingWorker] = {}
    SyntheticLicensingWorker.configure(monkeypatch, reads)

    def factory(identifier: str, email: str, directory: Path) -> SyntheticLicensingWorker:
        """Capture the independent worker for each synthetic account."""
        workers[email] = SyntheticLicensingWorker(identifier, email, directory)
        return workers[email]

    monkeypatch.setattr(runtime.bridge.service, "_worker_factory", factory)
    clients = [app.test_client(), app.test_client()]
    for client, email in zip(clients, ("first@example.invalid", "second@example.invalid"), strict=True):
        opened = runtime.bridge.service.open(email, "synthetic-password")
        assert opened.ok is True
        client.set_cookie(OPERATOR_SESSION_COOKIE_NAME, opened.token, secure=True)
    try:
        yield clients, workers, reads
    finally:
        runtime.close()


class TestSignedInRoutes:
    """Exercise owner isolation with the real services and all three snapshot writers."""

    @staticmethod
    def completed(client: Any, status_url: str) -> dict[str, Any]:
        """Wait for the HTTP-visible terminal state without assuming thread timing."""
        deadline = monotonic() + 5
        while monotonic() < deadline:
            response = client.get(status_url, base_url="https://localhost")
            assert response.status_code == 200
            body = response.get_json()
            if body["status"] in ("complete", "failed", "cancelled"):
                return body
            sleep(0.01)
        pytest.fail("The synthetic licensing job did not finish within five seconds.")

    def test_account_discovery_and_selection_are_isolated(self, operator_browsers: Any) -> None:
        """Neither discovery nor an explicit ungranted selection can cross accounts."""
        (first, second), _workers, reads = operator_browsers
        first_choices = first.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        second_choices = second.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        assert first_choices["organizations"][0]["name"] == "First"
        assert second_choices["organizations"][0]["name"] == "Second"
        refused = first.post(
            "/api/license-history/export",
            json={"organization_ids": [second_choices["organizations"][0]["org_id"]]},
            base_url="https://localhost",
        )
        assert refused.status_code == 403
        assert refused.get_json()["reason"] == "organization_not_granted"
        assert reads == []

    def test_completed_files_and_jobs_belong_to_one_browser(self, operator_browsers: Any) -> None:
        """Publish the complete three-format snapshot only to its authenticated owner."""
        (first, second), _workers, reads = operator_browsers
        choices = first.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        org_id = choices["organizations"][0]["org_id"]
        response = first.post(
            "/api/license-history/export", json={"organization_ids": [org_id]}, base_url="https://localhost"
        )
        assert response.status_code == 202
        status_url = response.get_json()["status_url"]
        result = self.completed(first, status_url)
        assert result["status"] == "complete"
        assert {entry["format"] for entry in result["files"]} == {"json", "yaml", "csv"}
        assert reads == [org_id]
        assert second.get(status_url, base_url="https://localhost").status_code == 404
        for entry in result["files"]:
            with first.get(entry["url"], base_url="https://localhost") as download:
                assert download.status_code == 200
                assert len(download.data) == entry["bytes"]
            assert second.get(entry["url"], base_url="https://localhost").status_code == 404

    def test_logout_removes_private_files_and_access(self, operator_browsers: Any) -> None:
        """Logout ends the worker, removes its output, and invalidates prior status links."""
        (first, second), workers, _reads = operator_browsers
        choices = first.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        submitted = first.post(
            "/api/license-history/export",
            json={"organization_ids": [choices["organizations"][0]["org_id"]]},
            base_url="https://localhost",
        ).get_json()
        result = self.completed(first, submitted["status_url"])
        assert result["status"] == "complete"
        directory = workers["first@example.invalid"].export_directory
        assert directory.is_dir()
        assert first.post("/operator/logout", base_url="https://localhost").status_code == 200
        assert not directory.exists()
        assert first.get(submitted["status_url"], base_url="https://localhost").status_code == 401
        assert first.get(result["files"][0]["url"], base_url="https://localhost").status_code == 401
        assert second.get("/api/license-history/organizations", base_url="https://localhost").status_code == 200

    def test_token_copied_before_logout_is_invalid_after_it(self, operator_browsers: Any) -> None:
        """A bearer token copied before logout resolves to no account after logout, on any client."""
        (first, _second), _workers, _reads = operator_browsers
        copied = first.get_cookie(OPERATOR_SESSION_COOKIE_NAME).value  # The value a copy of the cookie would hold
        assert first.post("/operator/logout", base_url="https://localhost").status_code == 200
        thief = first.application.test_client()  # A different browser that holds only the copied value
        thief.set_cookie(OPERATOR_SESSION_COOKIE_NAME, copied, secure=True)
        state = thief.get("/license-history/state", base_url="https://localhost").get_json()
        assert state["state"] != "signed_in"  # No account identity is returned
        assert "account_email" not in state or state["account_email"] is None
        refused = thief.get("/api/license-history/organizations", base_url="https://localhost")
        assert refused.status_code == 401
        assert refused.get_json()["reason"] == "session_not_found"

    def test_expired_session_refuses_without_shared_fallback_and_deletes_files(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An expired request refuses at once, never reads shared settings, and deletes the session's files."""
        (first, _second), workers, _reads = operator_browsers
        runtime = first.application.extensions[RUNTIME_KEY]
        directory = workers["first@example.invalid"].export_directory
        private_file = directory / "private-output.json"  # A private file the session owns
        private_file.write_text("{}", encoding="utf-8")  # Synthetic content only
        monkeypatch.setattr(runtime.bridge.service._store, "_clock", lambda: datetime.now(UTC) + timedelta(days=2))
        response = first.get("/api/license-history/organizations", base_url="https://localhost")
        assert response.status_code == 401  # Refused, and the guard fixture fails the test if shared settings are read
        assert response.get_json()["reason"] == "session_not_found"
        assert not directory.exists()  # Private files are deleted by the expiry cleanup, not by a later request

    def test_shared_sentinel_survives_logout_and_expiry_sweep(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Logout and the expiry sweep remove only the session folder, never an unrelated shared file."""
        (first, _second), workers, _reads = operator_browsers
        runtime = first.application.extensions[RUNTIME_KEY]
        directory = workers["first@example.invalid"].export_directory
        sentinel = directory.parents[1] / "shared-sentinel.txt"  # Under DATA_DIR, outside every session folder
        sentinel.write_text("shared", encoding="utf-8")  # Synthetic shared content
        assert first.post("/operator/logout", base_url="https://localhost").status_code == 200
        assert not directory.exists()  # The session folder is gone
        assert sentinel.read_text(encoding="utf-8") == "shared"  # The shared file is untouched by logout
        second_directory = workers["second@example.invalid"].export_directory
        monkeypatch.setattr(runtime.bridge.service._store, "_clock", lambda: datetime.now(UTC) + timedelta(days=2))
        assert runtime.maintenance.sweep_once() == 1  # The other browser expired and was cleaned up
        assert not second_directory.exists()
        assert sentinel.read_text(encoding="utf-8") == "shared"  # The sweep never touches shared files

    def test_unfinished_files_are_not_downloadable(self, operator_browsers: Any) -> None:
        """A generated filename cannot expose a file before export validation completes."""
        (first, _second), workers, _reads = operator_browsers
        choices = first.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        worker = workers["first@example.invalid"]
        worker.finish.clear()
        try:
            submitted = first.post(
                "/api/license-history/export",
                json={"organization_ids": [choices["organizations"][0]["org_id"]]},
                base_url="https://localhost",
            )
            assert submitted.status_code == 202
            assert worker.written.wait(5)
            filename = next(worker.export_directory.glob("*.json")).name
            with first.get(f"/api/license-history/download/{filename}", base_url="https://localhost") as refused:
                assert refused.status_code == 404
        finally:
            worker.finish.set()


class TestActiveExports:
    """Verify session cancellation and independent owners while real writers run."""

    @staticmethod
    def start(client: Any, workers: dict[str, SyntheticLicensingWorker], email: str) -> tuple[Any, Any, Any]:
        """Pause the reply only after the real writers finish their private files."""
        choices = client.get("/api/license-history/organizations", base_url="https://localhost").get_json()
        worker = workers[email]
        worker.finish.clear()
        submitted = client.post(
            "/api/license-history/export",
            json={"organization_ids": [choices["organizations"][0]["org_id"]]},
            base_url="https://localhost",
        )
        assert submitted.status_code == 202
        assert worker.written.wait(5)
        return worker, submitted.get_json(), choices

    def test_busy_export_refuses_another_job_and_reads_without_waiting(self, operator_browsers: Any) -> None:
        """A blocked worker must not block HTTP discovery, comparison, or duplicate-job refusals."""
        (first, _second), workers, reads = operator_browsers
        worker, submitted, choices = self.start(first, workers, "first@example.invalid")
        try:
            started = monotonic()
            responses = [
                first.get("/api/license-history/organizations", base_url="https://localhost"),
                first.post(
                    "/api/license-comparison",
                    json={"organization_ids": [choices["organizations"][0]["org_id"]]},
                    base_url="https://localhost",
                ),
                first.post(
                    "/api/license-history/export",
                    json={"organization_ids": [choices["organizations"][0]["org_id"]]},
                    base_url="https://localhost",
                ),
            ]
            assert monotonic() - started < 1
            assert [response.status_code for response in responses] == [409, 409, 409]
            assert all(response.get_json()["reason"] == "job_in_progress" for response in responses)
            assert reads == [choices["organizations"][0]["org_id"]]
        finally:
            worker.finish.set()
        assert TestSignedInRoutes.completed(first, submitted["status_url"])["status"] == "complete"

    @pytest.mark.parametrize("ending", ["logout", "expiry"])
    def test_session_end_cancels_a_running_export_before_deleting_files(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch, ending: str
    ) -> None:
        """A late successful worker reply cannot publish files after logout or expiry."""
        (first, second), workers, _reads = operator_browsers
        worker, submitted, _choices = self.start(first, workers, "first@example.invalid")
        runtime = first.application.extensions[RUNTIME_KEY]
        owner = sha256(first.get_cookie(OPERATOR_SESSION_COOKIE_NAME).value.encode("ascii")).hexdigest()
        sentinel = worker.export_directory.parents[1] / "shared-sentinel.txt"
        sentinel.write_text("shared", encoding="utf-8")
        try:
            if ending == "logout":
                assert first.post("/operator/logout", base_url="https://localhost").status_code == 200
                assert (
                    second.get("/license-history/state", base_url="https://localhost").get_json()["state"]
                    == "signed_in"
                )
            else:
                monkeypatch.setattr(
                    runtime.bridge.service._store, "_clock", lambda: datetime.now(UTC) + timedelta(days=2)
                )
                assert runtime.maintenance.sweep_once() == 2
            assert worker.finish.is_set()
            assert not worker.export_directory.exists()
            assert sentinel.read_text(encoding="utf-8") == "shared"
            record = runtime.bridge.jobs.get(owner, submitted["job_id"])
            assert record is None or record["status"] == "cancelled"
            assert first.get(submitted["status_url"], base_url="https://localhost").status_code == 401
        finally:
            worker.finish.set()

    def test_same_organization_exports_use_distinct_owner_directories(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Two authorized accounts can export the same organization without sharing files."""
        (first, second), workers, reads = operator_browsers
        organization = {"id": "00000000-0000-0000-0000-000000000001", "name": "Shared grant"}
        monkeypatch.setattr(
            licensing_api.msp_orgs_api,
            "listMspOrgs",
            lambda *_args, **_kwargs: SimpleNamespace(
                status_code=200,
                data=[organization],
                next=None,
                headers={"X-Page-Limit": "1000", "X-Page-Page": "1", "X-Page-Total": "1"},  # One complete one-row page.
            ),
        )
        first_worker, first_job, _choices = self.start(first, workers, "first@example.invalid")
        try:
            second_worker, second_job, _choices = self.start(second, workers, "second@example.invalid")
            try:
                assert first_worker.export_directory != second_worker.export_directory
                assert len(list(first_worker.export_directory.iterdir())) == 3
                assert len(list(second_worker.export_directory.iterdir())) == 3
                assert reads == [organization["id"], organization["id"]]
            finally:
                second_worker.finish.set()
        finally:
            first_worker.finish.set()
        first_result = TestSignedInRoutes.completed(first, first_job["status_url"])
        second_result = TestSignedInRoutes.completed(second, second_job["status_url"])
        assert first_result["status"] == second_result["status"] == "complete"
        assert {entry["filename"] for entry in first_result["files"]}.isdisjoint(
            {entry["filename"] for entry in second_result["files"]}
        )

    def test_worker_timeout_cancels_publication_and_keeps_secrets_out_of_logs(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A lost export reply ends its session and removes files without logging sensitive reply fields."""
        (first, _second), workers, _reads = operator_browsers
        worker = workers["first@example.invalid"]
        original_request = worker.request
        token = first.get_cookie(OPERATOR_SESSION_COOKIE_NAME).value
        owner = sha256(token.encode("ascii")).hexdigest()

        def timed_out(identifier: str, message: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            """Keep the real writers, then simulate losing the worker reply."""
            result = original_request(identifier, message, timeout)
            if message.get("command") == "history_export":
                return {"ok": False, "reason": "timeout", "error": "synthetic-sensitive-provider-error"}
            return result

        monkeypatch.setattr(worker, "request", timed_out)
        caplog.set_level("DEBUG")
        worker, submitted, _choices = self.start(first, workers, "first@example.invalid")
        runtime = first.application.extensions[RUNTIME_KEY]
        future = runtime.bridge.jobs._jobs[submitted["job_id"]].future
        worker.finish.set()
        future.result(timeout=5)
        assert not worker.export_directory.exists()
        assert runtime.bridge.jobs.get(owner, submitted["job_id"])["status"] == "cancelled"
        assert first.get(submitted["status_url"], base_url="https://localhost").status_code == 401
        assert all(
            secret not in caplog.text
            for secret in (token, owner, "synthetic-password", "synthetic-sensitive-provider-error")
        )


class TestComparisonOwnership:
    """Keep synchronous comparison exports inside the authenticated owner's folder."""

    def test_comparison_and_its_csv_use_only_the_current_account(
        self, operator_browsers: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Real comparison services must refuse another account's grant and isolate CSV output."""
        (first, second), workers, _reads = operator_browsers
        empty_reply = SimpleNamespace(status_code=200, data=[], next=None)
        monkeypatch.setattr(licensing_api.inventory_api, "getOrgInventory", lambda *_args, **_kwargs: empty_reply)
        monkeypatch.setattr(licensing_api.license_types_api, "listLicenseTypes", lambda *_args, **_kwargs: empty_reply)
        choices = first.get("/api/license-comparison/organizations", base_url="https://localhost").get_json()
        assert second.get("/api/license-comparison/organizations", base_url="https://localhost").status_code == 200
        selection = {"organization_ids": [choices["organizations"][0]["org_id"]]}
        comparison = first.post("/api/license-comparison", json=selection, base_url="https://localhost")
        assert comparison.status_code == 200
        assert comparison.get_json()["results"][0]["name"] == "First"
        assert second.post("/api/license-comparison", json=selection, base_url="https://localhost").status_code == 403
        with first.post(
            "/api/license-comparison/export",
            json={
                "columns": ["Organization", "Status", "APs", "Switches", "Gateways", "Total devices"],
                "rows": [[comparison.get_json()["results"][0]["name"], "success", "0", "0", "0", "0"]],
            },
            base_url="https://localhost",
        ) as download:
            assert download.status_code == 200
            assert "text/csv" in download.content_type
            assert b"First" in download.data
        assert len(list(workers["first@example.invalid"].export_directory.rglob("*.csv"))) == 1
        assert list(workers["second@example.invalid"].export_directory.rglob("*.csv")) == []

    def test_account_lifecycle_logs_do_not_include_account_or_session_identifiers(
        self, operator_browsers: Any, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A verified upstream identifier can contain an email, so lifecycle logs must omit it."""
        (first, _second), _workers, _reads = operator_browsers
        service = first.application.extensions[RUNTIME_KEY].bridge.service
        caplog.set_level("DEBUG")
        service.close(first.get_cookie(OPERATOR_SESSION_COOKIE_NAME).value)
        opened = service.open("first@example.invalid", "synthetic-password")
        assert opened.ok is True
        service.close(opened.token)
        assert all(
            secret not in caplog.text
            for secret in (
                "first@example.invalid",
                "synthetic-password",
                opened.token,
                sha256(opened.token.encode("ascii")).hexdigest(),
            )
        )
