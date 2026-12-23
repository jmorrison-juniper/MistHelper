"""Flask application factory for the MistHelper web portal.

WebPortalApp creates and configures the Flask app instance,
registers blueprints, injects shared dependencies, and applies
security middleware.
"""

import atexit
import logging
import os
from typing import Any

from flask import Flask, Response, send_from_directory

from web_portal.services.config import PortalConfigLoader, SecurityMiddleware, ThemeManager
from web_portal.services.input_hook import InputInterceptor

logger = logging.getLogger(__name__)  # Use a module logger so records include this module name.
FAVICON_ROUTE = "/favicon.ico"  # Browsers and crawlers request this fixed path.
FAVICON_ASSET = "favicon.svg"  # Reuse the icon that issue 2398 added.
FAVICON_MIMETYPE = "image/svg+xml"  # Tell clients that the icon is an SVG document.
FAVICON_CACHE_SECONDS = 86400  # Cache the small icon for one day.


class WebPortalApp:
    """Factory for creating the Flask web portal application.

    Usage:
        app = WebPortalApp.create_app(apisession, menu_actions, org_id)
        app.run(port=8055)
    """

    # app.config key that records whether shutdown_app() already ran for this app.
    SHUTDOWN_DONE_CONFIG_KEY = "SHUTDOWN_DONE"

    @staticmethod
    def create_app(
        apisession: Any | None,
        menu_actions: dict[str, Any],
        org_id: str | None,
    ) -> Flask:
        """Create and configure the Flask application instance."""
        app = Flask(
            __name__,
            template_folder=WebPortalApp._get_template_dir(),
            static_folder=WebPortalApp._get_static_dir(),
        )
        config = WebPortalApp._load_portal_config(app)
        WebPortalApp._load_webhook_config(app)
        WebPortalApp._inject_dependencies(app, apisession, menu_actions, org_id)
        WebPortalApp._setup_theme_manager(app, config)
        WebPortalApp._apply_security(app, config)
        WebPortalApp._register_blueprints(app)
        WebPortalApp._register_context_processor(app)
        WebPortalApp._register_favicon_route(app)  # Answer the direct browser icon request.
        WebPortalApp._register_shutdown_hook(app)  # Wire teardown now, so every app built here shuts down cleanly.
        WebPortalApp._start_wan_refresh_worker(app)
        InputInterceptor.install()
        return app

    @staticmethod
    def _get_template_dir() -> str:
        """Return absolute path to the templates directory."""
        base = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base, "templates")

    @staticmethod
    def _get_static_dir() -> str:
        """Return absolute path to the static assets directory."""
        base = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base, "static")

    @staticmethod
    def _register_favicon_route(app: Flask) -> None:
        """Register the direct favicon path.

        Why:
            Some clients request `/favicon.ico` without reading the page
            markup. The route reuses the shipped SVG icon, so those clients
            do not create a 404 log line.
        """
        logger.info("Registering the web portal favicon route")  # Log before the route table change.
        app.add_url_rule(  # Add the direct route without changing the static folder behavior.
            FAVICON_ROUTE,
            endpoint="favicon",
            view_func=WebPortalApp._serve_favicon,
        )
        logger.debug("Registered the web portal favicon route")  # Confirm the route table change.

    @staticmethod
    def _serve_favicon() -> Response:
        """Serve the shipped favicon from the direct browser path.

        Why:
            The page keeps the SVG icon declaration. This route serves the same
            file when a client requests the legacy path directly.
        """
        logger.info("Serving the web portal favicon")  # Log before Flask reads the static asset.
        response = send_from_directory(  # Serve the existing asset through Flask static helpers.
            WebPortalApp._get_static_dir(),
            FAVICON_ASSET,
            mimetype=FAVICON_MIMETYPE,
            max_age=FAVICON_CACHE_SECONDS,
        )
        response.cache_control.public = True  # Allow shared caches to keep this immutable asset briefly.
        response.cache_control.max_age = FAVICON_CACHE_SECONDS  # Keep the cache header explicit for tests.
        logger.debug("Served the web portal favicon with status %s", response.status_code)  # Log the result.
        return response  # Return the prepared asset response to the client.

    @staticmethod
    def _load_portal_config(app: Flask) -> dict:
        """Load ENV configuration and apply to Flask app."""
        loader = PortalConfigLoader()
        config = loader.load_config()
        app.config["PORTAL"] = config
        app.secret_key = config["secret_key"]
        return config

    @staticmethod
    def _load_webhook_config(app: Flask) -> None:
        """Load the webhook receiver settings from the environment.

        Issue #1907: the route read WEBHOOK_SECRET, but no code wrote
        the key. The secret was always empty, so the signature check
        never ran. This method is the single writer of that key.
        """
        from web_portal.routes.webhooks import WEBHOOK_ENABLED_CONFIG_KEY, WEBHOOK_SECRET_CONFIG_KEY

        raw_enabled = os.environ.get(
            WEBHOOK_ENABLED_CONFIG_KEY, "true"
        )  # WHY: match the src/foundation/persistence/db default.
        enabled = raw_enabled.strip().lower() == "true"  # WHY: only the exact word "true" turns the route on.
        app.config[WEBHOOK_ENABLED_CONFIG_KEY] = enabled
        app.config[WEBHOOK_SECRET_CONFIG_KEY] = os.environ.get(WEBHOOK_SECRET_CONFIG_KEY, "").strip()
        logger.info("Webhook receiver enabled=%s", enabled)  # WHY: log the setting, never the secret.
        if app.config[WEBHOOK_SECRET_CONFIG_KEY]:  # WHY: a branch reports the state without logging the value.
            logger.debug("Webhook receiver found a configured secret")
        elif enabled:
            logger.error(
                "Webhook receiver is enabled, but WEBHOOK_SECRET is empty. "
                "The portal rejects every webhook with code 503 until you set the secret."
            )  # WHY: an operator must see the cause before the first 503 reply arrives.
        else:
            logger.debug("Webhook receiver is off and holds no secret")

    @staticmethod
    def _inject_dependencies(
        app: Flask,
        apisession: Any | None,
        menu_actions: dict[str, Any],
        org_id: str | None,
    ) -> None:
        """Store shared MistHelper objects on app.config."""
        from web_portal.services.event_bus import PortalEventBus

        app.config["APISESSION"] = apisession
        if apisession is not None:
            from src.foundation.support.refactors.initialize_mist_session import MistSessionConfigurator

            MistSessionConfigurator.configure_shared_admission(apisession, org_id)
        app.config["MENU_ACTIONS"] = menu_actions
        app.config["ORG_ID"] = org_id
        data_dir = os.environ.get("DATA_DIR", "data")
        app.config["DATA_DIR"] = os.path.abspath(data_dir)

        event_bus = PortalEventBus()
        event_bus.start()
        app.config["EVENT_BUS"] = event_bus
        logger.info("Event bus started for SSE streaming")  # Report that the event bus is ready for portal requests.

    @staticmethod
    def _setup_theme_manager(app: Flask, config: dict) -> None:
        """Initialize ThemeManager and store on app.config."""
        themes_dir = os.path.join(WebPortalApp._get_static_dir(), "css", "themes")
        manager = ThemeManager(themes_dir, config.get("theme", "magenta"))
        manager.load_themes()
        app.config["THEME_MANAGER"] = manager

    @staticmethod
    def _apply_security(app: Flask, config: dict) -> None:
        """Apply security middleware to the Flask app."""
        middleware = SecurityMiddleware()
        middleware.apply(app, config.get("allowed_ips", []))
        logger.info("Security middleware applied")

    @staticmethod
    def _register_blueprints(app: Flask) -> None:
        """Register all route blueprints with the app."""
        from src.interfaces.portals.licensing_comparison import (
            licensing_comparison_bp,  # Load the comparison within the shared portal process.
        )
        from src.interfaces.portals.wan_dashboard import (
            wan_dashboard_bp,  # Reuse the existing portal for read-only WAN data.
        )
        from src.interfaces.wan_performance.presentation.routes import wan_performance_bp
        from src.mist.realtime.websocket_streams.web.blueprint.registry import (
            WebSocketBlueprint,  # Keep the existing live-stream route factory.
        )
        from web_portal.routes.dashboard import dashboard_bp  # Preserve the portal home route.
        from web_portal.routes.data import data_bp  # Preserve the shared data browser.
        from web_portal.routes.maps import maps_bp  # Preserve the map viewer.
        from web_portal.routes.operations import operations_bp  # Preserve the operation runner.
        from web_portal.routes.settings import settings_bp  # Preserve portal settings.

        logger.info("Registering web portal blueprints")  # Mark the route table update before registration.
        app.register_blueprint(dashboard_bp)  # Keep the portal home route available.
        app.register_blueprint(data_bp)  # Keep the shared data browser available.
        app.register_blueprint(operations_bp)  # Keep the operation runner available.
        app.register_blueprint(maps_bp)  # Keep the map viewer available.
        app.register_blueprint(WebSocketBlueprint.create())  # Keep the live-stream page and API routes.
        app.register_blueprint(settings_bp)  # Keep portal settings available.
        app.register_blueprint(licensing_comparison_bp)  # Add licensing comparison to the existing process.
        app.register_blueprint(wan_dashboard_bp)  # Add the WAN dashboard to the existing portal.
        app.register_blueprint(wan_performance_bp)  # Add the WAN performance live pages to the existing portal.
        app.config["WAN_DASHBOARD_NAV_ENABLED"] = (
            "wan_dashboard.page" in app.view_functions
        )  # Render the navigation only when the dashboard route is registered.
        app.config["LICENSING_COMPARISON_NAV_ENABLED"] = (
            "licensing_comparison.comparison_page" in app.view_functions
        )  # Render the navigation only when the feature route is registered.
        app.config["WAN_PERFORMANCE_NAV_ENABLED"] = (
            "wan_performance.live.overview" in app.view_functions
        )  # Render the navigation only when the live overview route is registered.
        WebPortalApp._register_webhook_blueprint(app)  # Keep the configured Mist webhook route.
        logger.debug("Registered web portal blueprints")  # Confirm that route registration completed.

    @staticmethod
    def _register_webhook_blueprint(app: Flask) -> None:
        """Register the Mist webhook receiver when the operator enables it.

        Issue #1907: no code registered this blueprint, so POST
        /api/webhook returned 404 and the receiver never worked. That
        broken state hid a latent hole, because the signature check
        behind the route also never ran.

        A disabled receiver serves no route, so an unwanted endpoint
        never reaches the dispatch path.
        """
        from web_portal.routes.webhooks import WEBHOOK_ENABLED_CONFIG_KEY, webhook_bp

        if not app.config.get(WEBHOOK_ENABLED_CONFIG_KEY, False):
            logger.info("Webhook receiver is disabled, so the portal does not serve /api/webhook")
            return

        app.register_blueprint(webhook_bp)
        csrf = app.config.get("csrf")  # WHY: SecurityMiddleware stores the CSRFProtect instance here.
        if csrf is not None:
            # Warning: Do not remove this exemption. It is not a weakness.
            # SecurityMiddleware protects every browser form with a CSRF
            # token. Mist Cloud is a machine caller and holds no token, so
            # an unexempt route answers 400 for every real webhook and the
            # signature check never runs. The HMAC signature authenticates
            # the sender here, and it is the stronger control, because it
            # covers the raw body as well as the sender.
            csrf.exempt(webhook_bp)
        logger.debug("Webhook receiver registered at POST /api/webhook")

    @staticmethod
    def _register_context_processor(app: Flask) -> None:
        """Inject branding variables into all templates."""

        @app.context_processor
        def inject_branding() -> dict:
            portal = app.config.get("PORTAL", {})
            theme_mgr = app.config.get("THEME_MANAGER")
            return {
                "portal_title": portal.get("title", "MistHelper"),
                "portal_logo": portal.get("logo_url", "/static/img/logo-default.svg"),
                "portal_accent": portal.get("accent_color", "#0d6efd"),
                "portal_theme": portal.get("theme", "magenta"),
                "available_themes": theme_mgr.get_themes() if theme_mgr else [],
            }

    @staticmethod
    def _register_shutdown_hook(app: Flask) -> None:
        """Register the atexit hook that stops the portal cleanly.

        Gunicorn never runs ``if __name__ == "__main__"``, so this hook is
        the reliable place to run teardown code inside the worker process.
        Gunicorn's graceful shutdown path calls ``sys.exit()``, and that
        call runs every registered ``atexit`` callback before the worker
        process ends.
        """
        logger.info("Registering the web portal shutdown hook")  # Log before the registration.
        atexit.register(WebPortalApp.shutdown_app, app)  # Run shutdown_app once, when the process exits.
        logger.debug("Web portal shutdown hook registered")

    @staticmethod
    def shutdown_app(app: Flask) -> None:
        """Stop the event bus and the operation pool for one app.

        A second call is a no-op. A duplicate ``atexit`` call at process
        exit, or a duplicate call from a test, must not raise or repeat
        the shutdown work.
        """
        if app.config.get(WebPortalApp.SHUTDOWN_DONE_CONFIG_KEY):
            # A prior call already ran, so skip the repeat work.
            logger.debug("Web portal shutdown already ran, skipping repeat call")
            return
        logger.info("Shutting down the web portal")  # One INFO line at the start, an operator can see it begin.
        app.config[WebPortalApp.SHUTDOWN_DONE_CONFIG_KEY] = True  # Mark done first, so a second call returns above.
        WebPortalApp._stop_wan_refresh_worker(app)
        WebPortalApp._stop_event_bus(app)
        WebPortalApp._stop_operation_executor(app)
        WebPortalApp._stop_websocket_sessions(app)  # Close live WebSocket streams before the process exits.
        logger.info("Web portal shutdown complete")  # One INFO line at the end, an operator can see a clean stop.

    @staticmethod
    def _start_wan_refresh_worker(app: Flask) -> None:
        """Start one shared-admission worker only when the setting is true and the services exist."""
        setting = os.environ.get("WAN_BACKGROUND_REFRESH", "false").strip().lower()  # Absent means off.
        if setting == "false":  # The worker is off.
            logger.info("WAN background refresh is disabled by configuration.")  # Explain why no worker starts.
            return  # Start no worker.
        if setting != "true":  # Reject any other value.
            logger.error("WAN_BACKGROUND_REFRESH must be true or false.")  # Name the accepted values.
            return  # Start no worker after an invalid value.
        if app.config.get("APISESSION") is None:  # The worker needs the Mist session.
            logger.info("WAN background refresh is disabled because no Mist session exists.")  # Explain the skip.
            return  # Start no worker without a session.
        from src.interfaces.wan_performance.background_refresh import (  # Load the worker after the gates pass.
            WanBackgroundRefreshWorker,
        )

        service = WebPortalApp._get_wan_refresh_service(app)  # Resolve the shared services.
        if service is None:  # The service gate already logged the cause.
            return  # Start no worker without shared services.
        worker = WanBackgroundRefreshWorker(service)  # Create the worker that runs the refresh loop.
        app.config["WAN_BACKGROUND_REFRESH_WORKER"] = worker  # Keep a handle for shutdown.
        logger.info("Start the WAN background refresh worker.")  # Log before the thread starts.
        worker.start()  # Start the refresh thread after every gate passed.
        logger.debug("WAN background refresh worker thread started.")  # Confirm the thread start.

    @staticmethod
    def _get_wan_refresh_service(app: Flask) -> Any | None:
        """Return a live service only when the existing shared admission and history work."""
        from src.interfaces.wan_performance.collection.request_admission import RequestLedger
        from src.interfaces.wan_performance.presentation.live_routes import LivePages

        try:
            if not RequestLedger.enabled():
                logger.info("WAN background refresh requires shared Redis admission.")
                return None
            with app.app_context():
                service = LivePages.service()
            if service.history is None:
                logger.info("WAN background refresh requires the selected history store.")
                return None
            return service
        except (ConnectionError, OSError, ValueError):
            logger.exception("WAN background refresh could not initialize its existing portal services.")
            return None

    @staticmethod
    def _stop_wan_refresh_worker(app: Flask) -> None:
        """Stop the worker before other portal resources close."""
        worker = app.config.get("WAN_BACKGROUND_REFRESH_WORKER")
        if worker is None:
            return
        worker.stop()
        logger.debug("WAN background refresh worker stopped.")

    @staticmethod
    def _stop_event_bus(app: Flask) -> None:
        """Stop the heartbeat thread if the app started an event bus."""
        event_bus = app.config.get("EVENT_BUS")  # An app that never started a bus has nothing to stop.
        if event_bus is None:
            logger.debug("No event bus to stop")
            return
        event_bus.stop()  # Join the heartbeat thread, so it does not outlive the app.
        logger.debug("Event bus stopped")

    @staticmethod
    def _stop_operation_executor(app: Flask) -> None:
        """Stop the operation pool if the app built one on first use."""
        executor = app.config.get("OPERATION_EXECUTOR")  # No operation ever ran, so there is nothing to drain.
        if executor is None:
            logger.debug("No operation executor to stop")
            return
        executor.shutdown()  # Wait for in-flight runs, then release the worker threads.
        logger.debug("Operation executor stopped")

    @staticmethod
    def _stop_websocket_sessions(app: Flask) -> None:
        """Stop the WebSocket session manager if the app built one."""
        from src.mist.realtime.websocket_streams.web.services.registry import (
            WebSocketServiceRegistry,
        )  # Import the app registry.

        logger.info("Stopping WebSocket sessions for the web portal")  # Log before the WebSocket shutdown.
        WebSocketServiceRegistry.stop_for_app(app)  # Stop each live WebSocket session and its reaper.
        logger.debug("WebSocket sessions stopped for the web portal")  # Confirm the WebSocket shutdown.
