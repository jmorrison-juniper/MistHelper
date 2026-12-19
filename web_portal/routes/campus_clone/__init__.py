"""Serve manual address previews only for the browser's verified MSP operator."""

from __future__ import annotations

import logging

from flask import Blueprint, Response, make_response, render_template, request

from src.interfaces.campus_clone.planning.addressing.placement.preview import LabPreview, PreviewError
from src.interfaces.portals.licensing_comparison.export.operator_access.operator_routes import (
    OperatorPortalRuntime,
    OperatorPortalSetup,
)

LOGGER = logging.getLogger(__name__)
campus_clone_bp = Blueprint("campus_clone", __name__, template_folder="templates")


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
        fields = ("sources", "pool", "protected", "hosts")
        form = request.form
        unexpected = set(form) - {*fields, "routing", "csrf_token"}
        if unexpected or len(form.getlist("routing")) > 1 or any(len(form.getlist(key)) != 1 for key in fields):
            return cls._render(400, "Submit one value per field. Reload the form and try again.")
        LOGGER.info("Preparing a manual campus address preview.")
        try:
            preview = LabPreview.build(form["sources"], form["pool"], form["protected"], form["hosts"])
            preview = preview.with_routing(form.get("routing", ""))
        except PreviewError as error:
            LOGGER.error("The campus address form failed validation.")
            return cls._render(422, str(error))
        refusal = cls.refusal()
        if refusal:
            return cls._render(*refusal)
        LOGGER.debug("The campus preview contains %d prefix pairs.", len(preview.prefixes))
        return cls._render(200, preview=preview)

    @staticmethod
    def _render(status: int, message: str = "", preview: LabPreview | None = None) -> Response:
        """Keep all results out of browser and proxy caches."""
        page = render_template("campus_clone.html", status=status, message=message, preview=preview)
        response = make_response(page, status)
        response.cache_control.no_store = True
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


campus_clone_bp.add_url_rule("/operations/campus-clone", "preview", CampusPreview.page, methods=["GET", "POST"])
