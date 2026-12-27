"""Serve private campus previews and template reviews for the verified MSP operator."""

from __future__ import annotations

import hmac
import logging

from flask import Blueprint, Response, current_app, make_response, render_template, request

from src.interfaces.campus_clone.cli.requests.directory import DirectoryPage, PreviewDirectory
from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import (
    OperatorPortalRuntime,
    OperatorPortalSetup,
)
from src.interfaces.campus_clone.cli.requests.switch import SwitchOutcome
from web_portal.routes.campus_clone.switch import SwitchForm, SwitchPage

LOGGER = logging.getLogger(__name__)
campus_clone_bp = Blueprint(
    "campus_clone",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/operations/campus-clone/assets",
)


class CampusSession:
    """Tie the form to one login without exposing the operator cookie or account."""

    @staticmethod
    def binding() -> str:
        """Separate this proof from the portal CSRF token and other signed values."""
        token = OperatorPortalRuntime.token()
        key = current_app.secret_key
        if not token or not key:
            raise RuntimeError("The campus session has no signing context.")
        secret = key.encode() if isinstance(key, str) else key
        return hmac.digest(secret, b"campus-preview\0" + token.encode(), "sha256").hex()

    @classmethod
    def matches(cls, values: list[str]) -> bool:
        """Reject absent, repeated, or malformed proofs before comparison."""
        if len(values) != 1 or not values[0].isascii():
            return False
        return hmac.compare_digest(values[0], cls.binding())

    @classmethod
    def check(cls) -> Response:
        """Return no identity or configuration when a tab checks its original login."""
        refusal = CampusPreview.refusal()
        if refusal:
            status = refusal[0]
        else:
            status = 204 if cls.matches(request.headers.getlist("X-Campus-Binding")) else 403
        response = make_response("", status)
        response.cache_control.no_store = True
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


class CampusPreview:
    """Check access before reading the form and before displaying private results."""

    @staticmethod
    def refusal() -> tuple[int, str] | None:
        """Do not consult the shared Mist session, even in shared credential mode."""
        if not OperatorPortalSetup.transport_secure():
            return 403, "Open the portal through HTTPS or on this computer at localhost."
        runtime = OperatorPortalRuntime.current()
        if runtime.closed or runtime.bridge is None or runtime.settings.mode != "operator":
            return 503, "The portal requires operator mode for a campus preview."
        token = runtime.token()
        status = runtime.bridge.service.status(token) if token else {}
        if status.get("signed_in") is not True:
            return 401, "Sign in with a Mist MSP account. Then return to this page."
        if status.get("msp_operator") is not True:
            return 403, "This account has no verified MSP access."
        return None

    @classmethod
    def page(cls) -> Response:
        """Reject duplicate fields and prevent an expired browser from receiving a result."""
        refusal = cls.refusal()
        if refusal:
            return cls._render(*refusal)
        if request.method != "POST":
            return cls._render(200)
        form = request.form
        if not CampusSession.matches(form.getlist("campus_binding")):
            return cls._render(403, "The MSP session changed. Open a new preview from Operations.")
        if "switch" in form:
            return cls._switch()
        try:
            selection = cls._selection()
        except ValueError:
            return cls._render(400, "Submit one value per field. Reload the form and try again.")
        return cls._submit(selection)

    @classmethod
    def _switch(cls) -> Response:
        """Recheck the original login before releasing any private result."""
        flow = SwitchForm.current()
        if flow is None:
            return cls._render(503, "The operator service does not support private template reviews.")
        try:
            step = SwitchForm.step()
        except ValueError:
            return cls._render(400, "Submit one value per field. Open a new review.")
        LOGGER.info("Processing the private template form: %s.", step)
        try:
            page = SwitchForm.submit(flow, step)
        except PermissionError:
            return cls._render(403, "The template review does not match this login.")
        except PreviewError as error:
            LOGGER.error("The private template operation did not complete.")
            return cls._switch_error(step, error)
        except (TypeError, ValueError, RecursionError):
            LOGGER.error("The switch selection or worker reply failed validation.")
            return cls._render(*(cls.refusal() or (422, "Check the MSP, sites, lab name, and address inputs.")))
        refusal = cls.refusal()
        LOGGER.debug("Processed the private template form: %s.", step)
        return cls._render(*refusal) if refusal else cls._render(200, switch=page)

    @classmethod
    def _switch_error(cls, step: str, error: PreviewError) -> Response:
        """Only the fixed recovery warning can survive the loss of the original login."""
        refusal = cls.refusal()
        if refusal and step == "apply" and str(error) == SwitchOutcome.UNKNOWN:
            return cls._render(refusal[0], SwitchOutcome.UNKNOWN)
        return cls._render(*(refusal or (422, str(error))))

    @staticmethod
    def _selection() -> tuple[str, ...] | None:
        """Separate directory posts from calculations and refuse any mixed or repeated fields."""
        form = request.form
        orgs = ("source_org", "destination_org")
        steps = {None: (), "organizations": (), "sites": orgs, "preview": (*orgs, "source_site", "destination_site")}
        step = form.get("scope")
        if step not in steps:
            raise ValueError("Unknown directory step.")
        keys = steps[step]
        expected = {"campus_binding", *keys}
        if step:
            expected.add("scope")
        if step in (None, "preview"):
            expected.update(("sources", "pool", "protected", "hosts"))
            expected.update({"routing"}.intersection(form))
        if set(form) - {"csrf_token"} != expected or any(len(form.getlist(key)) != 1 for key in form):
            raise ValueError("Invalid directory fields.")
        return tuple(form[key] for key in keys) if step else None

    @classmethod
    def _submit(cls, selection: tuple[str, ...] | None) -> Response:
        """Recheck the original session after each read and before displaying private data."""
        form = request.form
        directory = None
        preview = None
        LOGGER.info("Preparing a manual campus address preview.")
        try:
            if selection is None or len(selection) == 4:
                preview = LabPreview.build(form["sources"], form["pool"], form["protected"], form["hosts"])
                preview = preview.with_routing(form.get("routing", ""))
            if selection is not None:
                runtime = OperatorPortalRuntime.current()
                token = runtime.token()
                if not token or runtime.bridge is None:
                    return cls._render(401, "Sign in again.")
                directory = PreviewDirectory(runtime.bridge.service, token).page(selection)
        except PreviewError as error:
            LOGGER.error("The campus address form failed validation.")
            return cls._render(*(cls.refusal() or (422, str(error))))
        refusal = cls.refusal()
        if refusal:
            return cls._render(*refusal)
        LOGGER.debug("The campus preview contains %d prefix pairs.", len(preview.prefixes) if preview else 0)
        return cls._render(200, preview=preview, directory=directory)

    @staticmethod
    def _render(
        status: int,
        message: str = "",
        preview: LabPreview | None = None,
        directory: DirectoryPage | None = None,
        switch: SwitchPage | None = None,
    ) -> Response:
        """Keep all results out of browser and proxy caches."""
        binding = CampusSession.binding() if status in (200, 400, 422) else None
        flow = SwitchForm.current() if binding else None
        proof = SwitchForm.proof(flow, switch.review.reference) if flow and switch and switch.review else None
        page = render_template(
            "campus_clone.html",
            status=status,
            message=message,
            preview=preview,
            binding=binding,
            directory=directory,
            can_review=flow is not None,
            switch=switch,
            proof=proof,
        )
        response = make_response(page, status)
        response.cache_control.no_store = True
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


campus_clone_bp.add_url_rule("/operations/campus-clone", "preview", CampusPreview.page, methods=["GET", "POST"])
campus_clone_bp.add_url_rule("/operations/campus-clone/session", "session", CampusSession.check, methods=["GET"])
