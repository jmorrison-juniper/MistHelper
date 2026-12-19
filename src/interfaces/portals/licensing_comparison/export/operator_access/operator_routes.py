"""Register licensing-only browser authentication without changing the shared portal app."""

from __future__ import annotations

import atexit
import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from flask import Response, current_app, jsonify, render_template, request, url_for
from flask.blueprints import BlueprintSetupState

from src.interfaces.portals.licensing_comparison.export.history.selection import LicenseHistoryError
from src.interfaces.portals.licensing_comparison.export.operator_access.credential_mode import (
    CredentialModeResolver,
    OperatorSettings,
)
from src.interfaces.portals.licensing_comparison.export.operator_access.jobs.registry import OperatorExportJobs
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_bridge import (
    OperatorBrowserState,
    OperatorExportRequest,
    OperatorLicensingBridge,
)

if TYPE_CHECKING:
    from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable
    from src.mist.access.auth.operator.sessions.expiry_maintenance import SessionExpiryMaintenance

logger = logging.getLogger(__name__)
RUNTIME_KEY = "misthelper_licensing_operator"
SWEEP_CONFIG_KEY = "OPERATOR_SESSION_SWEEP_SECONDS"  # Optional app config override of the sweep interval


@dataclass(slots=True)
class OperatorPortalRuntime:
    """Keep the explicit credential policy, optional isolated licensing services, and the expiry sweep."""

    settings: OperatorSettings
    bridge: OperatorLicensingBridge | None
    attempts: AttemptTable | None = None  # Shared with the sign-in routes and the session close hook
    maintenance: SessionExpiryMaintenance | None = None  # Set only in operator mode
    closed: bool = False  # True once shutdown has begun, so a repeated call does nothing

    @staticmethod
    def current() -> OperatorPortalRuntime:
        """Require the runtime installed when the licensing blueprint was registered."""
        return cast(OperatorPortalRuntime, current_app.extensions[RUNTIME_KEY])

    @staticmethod
    def token() -> str | None:
        """Read only the opaque operator cookie, never a shared credential."""
        from src.mist.access.auth.operator.sessions.browser_attempts.identity import cookie_name_for_port
        from src.mist.access.auth.operator.sessions.session_store import SESSION_COOKIE_NAME

        portal = current_app.config.get("PORTAL") or {}  # Startup configuration provides the trusted listening port
        cookie_name = cookie_name_for_port(portal.get("web_port"), SESSION_COOKIE_NAME)  # Scope by portal origin
        return request.cookies.get(cookie_name)  # Ignore session cookies from other listening ports

    def account(self) -> dict[str, Any]:
        """Build safe template context after selecting the credential mode."""
        common = {"mode": self.settings.mode, "transport_secure": OperatorPortalSetup.transport_secure()}
        if self.bridge is None:
            available = current_app.config.get("APISESSION") is not None
            return {**common, "state": "shared" if available else "signed_out", "data_source": "shared_environment"}
        from src.mist.access.auth.operator.login.clouds import OperatorCloudCatalog

        token = self.token()
        details = self.bridge.service.status(token)
        signed_in = details.get("signed_in") is True
        return {
            **common,
            "state": "signed_in" if signed_in else "session_ended" if token else "signed_out",
            "account_email": details.get("account_email") if signed_in else None,
            "expires_at_utc": details.get("expires_at_utc") if signed_in else None,
            "cloud_hosts": OperatorCloudCatalog.choices(),
            "data_source": "operator_session",
        }

    def page(self, template: str) -> tuple[str, int]:
        """Keep sign-in pages reachable when no browser account exists."""
        account = self.account()
        available = account["state"] in ("signed_in", "shared")
        status = 503 if self.bridge is None and not available else 200
        return render_template(template, licensing_account=account, session_available=available), status

    def close(self) -> None:
        """Stop the expiry sweep, end every session, then release the job threads. Repeated calls do nothing."""
        from src.mist.access.auth.operator.sessions.session_store import OperatorCleanupError

        if self.closed:  # atexit and an explicit caller may both reach shutdown
            return  # Idempotent
        self.closed = True  # Later calls return at once
        try:  # The sweep must stop before any session is ended, so no expiry races shutdown
            if self.maintenance is not None:  # Operator mode installed a sweep
                self.maintenance.stop()  # Bounded wait for an in-flight sweep
        finally:  # Sessions and jobs are still released when the sweep stop fails
            if self.bridge is not None:  # Operator mode installed services
                try:  # Session cleanup failures are logged, and the job threads are always released
                    self.bridge.service.close_all()  # Owner cleanup for every live session
                except OperatorCleanupError:  # A release step failed, and the owner logged its step names
                    logger.error("Operator session cleanup failed during shutdown; see the earlier log lines")
                finally:  # Always release the job executor, even after a cleanup failure
                    self.bridge.jobs.close()  # Executor shutdown, safe to repeat


class OperatorPortalSetup:
    """Install isolated services through the licensing blueprint's registration hook."""

    @classmethod
    def register(cls, state: BlueprintSetupState) -> None:
        """Resolve the mode before constructing an operator service or shared-session reader."""
        settings = CredentialModeResolver.resolve(state.app.config)
        bridge: OperatorLicensingBridge | None = None  # Shared credentials stay outside operator mode
        attempts: AttemptTable | None = None  # One table owns delivered browser-session tokens
        if settings.mode == "operator":  # Operator routes share one bounded retention table
            from src.mist.access.auth.operator.sessions.browser_attempts.table import AttemptTable

            attempts = AttemptTable()  # The same instance closes sessions and serves sign-out cancellation
            bridge = cls.create(state, attempts)  # Owner callbacks use this table after successful cleanup
        runtime = OperatorPortalRuntime(settings, bridge, attempts=attempts)
        state.app.extensions[RUNTIME_KEY] = runtime
        atexit.register(runtime.close)
        if runtime.bridge is not None:  # Operator mode owns sessions, so one bounded sweep runs for them
            runtime.maintenance = cls.start_maintenance(state, runtime.bridge)
        for path, endpoint, view in (
            ("/operator/sign-in", "operator_sign_in", OperatorPortalViews.sign_in),
            ("/license-history/state", "operator_state", OperatorPortalViews.state),
            ("/api/license-history/organizations", "history_organizations", OperatorPortalViews.organizations),
            ("/api/license-history/export-jobs/<identifier>", "export_job", OperatorPortalViews.export_job),
        ):
            state.app.add_url_rule(path, f"licensing_comparison.{endpoint}", view, methods=["GET"])
        if runtime.bridge is not None:
            from src.mist.access.auth.operator.login.web import FixedWindowLoginThrottle, create_operator_blueprint

            throttle = FixedWindowLoginThrottle(5, timedelta(minutes=15))
            state.app.register_blueprint(
                create_operator_blueprint(runtime.bridge.service, throttle, attempts=runtime.attempts)
            )
        logger.debug("Registered licensing routes with credential mode %s.", settings.mode)

    @staticmethod
    def start_maintenance(state: BlueprintSetupState, bridge: OperatorLicensingBridge) -> SessionExpiryMaintenance:
        """Start the bounded expiry sweep. The interval comes from app config and is validated at startup."""
        from src.mist.access.auth.operator.sessions.expiry_maintenance import (
            DEFAULT_SWEEP_INTERVAL_SECONDS,
            SessionExpiryMaintenance,
        )

        interval = state.app.config.get(SWEEP_CONFIG_KEY, DEFAULT_SWEEP_INTERVAL_SECONDS)  # Optional override
        maintenance = SessionExpiryMaintenance(bridge.service.purge_expired, interval)  # Raises on a bad interval
        maintenance.start()  # One daemon thread, idempotent start
        logger.debug("Started the operator session expiry sweep.")  # Interval is not logged
        return maintenance

    @staticmethod
    def create(state: BlueprintSetupState, attempts: AttemptTable) -> OperatorLicensingBridge:
        """Bind worker cleanup and job cancellation to the same owner digest."""
        from src.mist.access.auth.operator.sessions.operator_sessions import OperatorSessionService
        from src.mist.access.auth.operator.sessions.session_store import OperatorSessionStore
        from src.mist.access.auth.operator.worker.worker_client import WorkerClient

        settings = CredentialModeResolver.resolve(state.app.config)
        jobs = OperatorExportJobs()
        snapshots: dict[str, OperatorBrowserState] = {}

        def closed(owner: str) -> None:
            """Remove only the ended browser's jobs and discovery metadata."""
            jobs.cancel(owner)
            snapshots.pop(owner, None)

        def worker(identifier: str, _email: str, directory: Path) -> WorkerClient:
            """Build a bounded process with no shared SDK session."""
            return WorkerClient(identifier, request_timeout_seconds=60, export_directory=directory)

        store = OperatorSessionStore(ttl=timedelta(seconds=settings.ttl_seconds))
        service = OperatorSessionService(
            store,
            worker,
            Path(state.app.config.get("DATA_DIR", "data")),
            closed,
            on_session_closed=attempts.discard_session_digest,
        )
        return OperatorLicensingBridge(service, jobs, snapshots)

    @staticmethod
    def transport_secure() -> bool:
        """Permit local HTTP only for the original socket peer, not a forwarded address."""
        from src.mist.access.auth.operator.login.login_policy import is_loopback_address, socket_peer_address

        return request.is_secure or is_loopback_address(socket_peer_address(request.environ))

    @staticmethod
    def no_store(response: Response) -> Response:
        """Prevent per-browser licensing pages and replies from entering shared caches."""
        response.headers["Cache-Control"] = "no-store"
        return response

    @staticmethod
    def refused(error: LicenseHistoryError) -> tuple[Response, int]:
        """Keep validation failures explicit without returning worker error bodies."""
        logger.warning("Refused a licensing request with HTTP %d.", error.status)
        return (
            jsonify({"reason": error.message, "error": "The licensing request could not be completed."}),
            error.status,
        )


class OperatorPortalViews:
    """Serve the browser account state, discovery alias, and owner-bound export status."""

    @staticmethod
    def sign_in() -> tuple[str, int]:
        """Render the account form without requiring an existing account session."""
        return OperatorPortalRuntime.current().page("operator_sign_in.html")

    @staticmethod
    def state() -> tuple[Response, int]:
        """Expose safe account state without an SDK object or organization data."""
        return jsonify(OperatorPortalRuntime.current().account()), 200

    @staticmethod
    def organizations() -> tuple[Response, int]:
        """Reuse the same mode-aware organization route as comparison."""
        from src.interfaces.portals.licensing_comparison.routes import organizations

        return organizations()

    @staticmethod
    def export_job(identifier: str) -> tuple[Response, int]:
        """Return a job only to the live browser account that submitted it."""
        runtime = OperatorPortalRuntime.current()
        bridge, token = runtime.bridge, runtime.token()
        if bridge is None or not token or bridge.service.status(token).get("signed_in") is not True:
            return jsonify({"reason": "session_not_found"}), 401
        owner = OperatorExportRequest.owner(token)
        body = bridge.jobs.get(owner, identifier) if re.fullmatch(r"[0-9a-f]{32}", identifier) else None
        snapshot = bridge.snapshots.get(owner)
        if body is None or snapshot is None:
            return jsonify({"reason": "job_not_found"}), 404
        if body["status"] == "complete":
            snapshot.allowed_files.update(entry["filename"] for entry in body["files"])
        body["files"] = [
            {**entry, "url": url_for("licensing_comparison.download_history", filename=entry["filename"])}
            for entry in body["files"]
        ]
        return jsonify(body), 200
