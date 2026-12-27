"""Expose the licensing comparison blueprint for the existing MistHelper portal."""

__lazy_modules__ = ("src.interfaces.portals.licensing_comparison.routes",)  # Private workers need the API, not Flask.

from src.interfaces.portals.licensing_comparison.routes import licensing_comparison_bp

__all__ = ["licensing_comparison_bp"]
