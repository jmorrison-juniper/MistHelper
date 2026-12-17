"""Expose the licensing comparison blueprint for the existing MistHelper portal."""

from flask import Blueprint

from .export.history.selection import LicenseHistoryError

licensing_comparison_bp = Blueprint(
    "licensing_comparison",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/licensing-comparison/static",
)

# These imports register decorators against the blueprint created above.
from src.interfaces.portals.licensing_comparison import routes as _routes  # noqa: E402,F401
from src.interfaces.portals.licensing_comparison.export.history import routes as _history_routes  # noqa: E402,F401

from .export.operator_access import operator_routes as _operator_routes  # noqa: E402

licensing_comparison_bp.record_once(_operator_routes.OperatorPortalSetup.register)
licensing_comparison_bp.after_request(_operator_routes.OperatorPortalSetup.no_store)
licensing_comparison_bp.register_error_handler(LicenseHistoryError, _operator_routes.OperatorPortalSetup.refused)

__all__ = ["licensing_comparison_bp"]
